"""Integration tests for OIDC API endpoints via TestClient."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from authglow.api.oidc import router


def _make_test_token(jwt_service, sub, scopes=None, audience="test-client-id"):
    """Helper to create a valid, aud-bound access token JWT (OIDC Core §3.1.3.7)."""

    if scopes is None:
        scopes = ["openid", "profile", "email"]
    return jwt_service.create_access_token(
        user_id=sub,
        email=f"{sub}@example.com",
        scopes=scopes,
        audience=audience,
    )


@pytest.fixture
def _userinfo_app():
    """Create a fresh FastAPI app with the OIDC router for each test."""
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


class TestUserInfoEndpoint:
    def test_userinfo_success(self, jwt_service, _userinfo_app, test_settings):
        token = _make_test_token(jwt_service, sub="userinfo-test-001")

        from authglow.models.user import User
        from authglow.services.password import hash_password

        mock_user = User(
            id="userinfo-test-001",
            email="userinfo-test-001@example.com",
            hashed_password=hash_password("TestP@ss123!"),
            is_active=True,
            email_verified=True,
            scopes=["read"],
            first_name="Test",
            last_name="User",
        )

        with patch("authglow.services.oidc.UserStorage") as MockStorage:
            mock_storage = MagicMock()
            mock_storage.get_user = AsyncMock(return_value=mock_user)
            MockStorage.return_value = mock_storage

            response = _userinfo_app.get(
                "/oauth2/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["sub"] == "userinfo-test-001"
        assert data["email"] == "userinfo-test-001@example.com"
        assert data["name"] == "Test User"

    def test_userinfo_missing_openid_scope(self, jwt_service, _userinfo_app):
        token = _make_test_token(jwt_service, sub="userinfo-test-002", scopes=["email"])

        response = _userinfo_app.get(
            "/oauth2/userinfo",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 403
        assert "openid" in response.json()["detail"].lower()

    @pytest.mark.parametrize("typ", ["at+jwt", "application/at+jwt"])
    def test_userinfo_rejects_both_bound_typ_variants(
        self, jwt_service, _userinfo_app, typ
    ):
        token = jwt_service.create_access_token(
            user_id="userinfo-test-typ",
            email="userinfo-test-typ@example.com",
            scopes=["openid", "mcp:tools"],
            audience="https://mcp.example.com/mcp",
            azp="test-client-id",
            client_id="test-client-id",
            typ=typ,
        )
        response = _userinfo_app.get(
            "/oauth2/userinfo",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 401, response.text

    def test_userinfo_rejects_token_without_audience(self, _userinfo_app, test_settings):
        """OA-403: legacy tokens without `aud` → 401, never userinfo."""
        from datetime import timedelta

        import jwt as pyjwt

        from authglow.core.crypto import decrypt_private_key
        from authglow.core.datetime import utcnow

        with open(test_settings.private_key_path, "rb") as fh:
            private_key = decrypt_private_key(fh.read(), secret_key=test_settings.secret_key)
        now = utcnow()
        token = pyjwt.encode(
            {
                "iss": test_settings.issuer,
                "sub": "userinfo-test-003",
                "email": "userinfo-test-003@example.com",
                "scope": "openid read",
                "exp": now + timedelta(minutes=30),
                "iat": now,
                "jti": "audless-jti",
                "token_type": "access",
            },
            private_key,
            algorithm="RS256",
        )

        response = _userinfo_app.get(
            "/oauth2/userinfo",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 401, response.text
        assert "audience" in response.json()["detail"].lower()

    def test_userinfo_invalid_token(self, _userinfo_app):
        response = _userinfo_app.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer invalid.token.here"},
        )
        assert response.status_code == 401

    def test_userinfo_no_auth_header(self, _userinfo_app):
        response = _userinfo_app.get("/oauth2/userinfo")
        assert response.status_code in (401, 403)

    def test_userinfo_user_not_found(self, jwt_service, _userinfo_app):
        token = _make_test_token(jwt_service, sub="nonexistent-user")

        with patch("authglow.services.oidc.UserStorage") as MockStorage:
            mock_storage = MagicMock()
            mock_storage.get_user = AsyncMock(return_value=None)
            MockStorage.return_value = mock_storage

            response = _userinfo_app.get(
                "/oauth2/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert response.status_code == 404

    def _user_without_profile(self):
        from authglow.models.user import User
        from authglow.services.password import hash_password

        return User(
            id="userinfo-test-004",
            email="userinfo-test-004@example.com",
            hashed_password=hash_password("TestP@ss123!"),
            is_active=True,
            scopes=["read"],
        )

    def test_userinfo_omits_unset_claims(self, jwt_service, _userinfo_app):
        """OIDC Core §5.3.1: absent claims must be omitted, never null."""
        token = _make_test_token(jwt_service, sub="userinfo-test-004", scopes=["openid"])
        with patch("authglow.services.oidc.UserStorage") as MockStorage:
            mock_storage = MagicMock()
            mock_storage.get_user = AsyncMock(return_value=self._user_without_profile())
            MockStorage.return_value = mock_storage
            response = _userinfo_app.get(
                "/oauth2/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )
        assert response.status_code == 200
        data = response.json()
        assert data["sub"] == "userinfo-test-004"
        assert all(v is not None for v in data.values()), data
        assert "name" not in data and "email" not in data

    def test_userinfo_post_with_bearer_header(self, jwt_service, _userinfo_app):
        """OIDC Core §5.3.1: UserInfo MUST support POST as well as GET."""
        token = _make_test_token(jwt_service, sub="userinfo-test-004", scopes=["openid"])
        with patch("authglow.services.oidc.UserStorage") as MockStorage:
            mock_storage = MagicMock()
            mock_storage.get_user = AsyncMock(return_value=self._user_without_profile())
            MockStorage.return_value = mock_storage
            response = _userinfo_app.post(
                "/oauth2/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )
        assert response.status_code == 200, response.text
        assert response.json()["sub"] == "userinfo-test-004"

    def test_userinfo_post_with_body_token(self, jwt_service, _userinfo_app):
        """OIDC Core §5.3.1: POST also accepts the token in the form body."""
        token = _make_test_token(jwt_service, sub="userinfo-test-004", scopes=["openid"])
        with patch("authglow.services.oidc.UserStorage") as MockStorage:
            mock_storage = MagicMock()
            mock_storage.get_user = AsyncMock(return_value=self._user_without_profile())
            MockStorage.return_value = mock_storage
            response = _userinfo_app.post(
                "/oauth2/userinfo",
                data={"access_token": token},
            )
        assert response.status_code == 200, response.text
        assert response.json()["sub"] == "userinfo-test-004"
