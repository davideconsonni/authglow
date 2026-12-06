import base64
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from authglow.models.user import User
from authglow.services.password import hash_password


class TestAuthAPIEndpointStructure:
    def test_auth_router_has_key_endpoints(self):
        from authglow.api.auth import router

        paths = set()
        for r in router.routes:
            if hasattr(r, "path"):
                paths.add(r.path)
            elif hasattr(r, "routes"):
                for sr in r.routes:
                    if hasattr(sr, "path"):
                        paths.add(sr.path)
        assert "/oauth2/token" in paths
        assert "/api/token" not in paths
        assert "/api/oauth2/authorize" in paths
        assert "/api/token/api-key" in paths

    def test_token_endpoint_code_references_authorization_code(self):
        import inspect

        from authglow.api.auth import token_endpoint

        source = inspect.getsource(token_endpoint)
        assert "authorization_code" in source
        assert "client_credentials" in source
        assert "refresh_token" in source


class TestExtractBasicAuth:
    def test_extract_from_valid_basic_auth(self):
        from authglow.api.auth import _extract_basic_auth

        creds = base64.b64encode(b"myclientid:myclientsecret").decode()
        request = MagicMock()
        request.headers.get.return_value = f"Basic {creds}"
        cid, csec = _extract_basic_auth(request)
        assert cid == "myclientid"
        assert csec == "myclientsecret"

    def test_extract_from_basic_auth_with_colon_in_secret(self):
        from authglow.api.auth import _extract_basic_auth

        creds = base64.b64encode(b"myclientid:secret:with:colons").decode()
        request = MagicMock()
        request.headers.get.return_value = f"Basic {creds}"
        cid, csec = _extract_basic_auth(request)
        assert cid == "myclientid"
        assert csec == "secret:with:colons"

    def test_returns_none_for_missing_header(self):
        from authglow.api.auth import _extract_basic_auth

        request = MagicMock()
        request.headers.get.return_value = ""
        cid, csec = _extract_basic_auth(request)
        assert cid is None
        assert csec is None

    def test_returns_none_for_bearer_token_header(self):
        from authglow.api.auth import _extract_basic_auth

        request = MagicMock()
        request.headers.get.return_value = "Bearer sometoken"
        cid, csec = _extract_basic_auth(request)
        assert cid is None
        assert csec is None

    def test_returns_none_for_malformed_basic_auth(self):
        from authglow.api.auth import _extract_basic_auth

        creds = base64.b64encode(b"nocolonhere").decode()
        request = MagicMock()
        request.headers.get.return_value = f"Basic {creds}"
        cid, csec = _extract_basic_auth(request)
        assert cid is None
        assert csec is None

    def test_returns_none_for_invalid_base64(self):
        from authglow.api.auth import _extract_basic_auth

        request = MagicMock()
        request.headers.get.return_value = "Basic !!!invalid!!!"
        cid, csec = _extract_basic_auth(request)
        assert cid is None
        assert csec is None


class TestTokenEndpointClientAuth:
    """Tests for C4: Token endpoint must authenticate the client during
    authorization_code exchange (RFC 6749 Section 4.1.3)."""

    def _make_auth_code(self, client_id="test-client-id", user_id="user-1"):
        from datetime import timedelta

        from authglow.core.datetime import utcnow
        from authglow.models.token import AuthorizationCode

        return AuthorizationCode(
            client_id=client_id,
            user_id=user_id,
            redirect_uri="http://localhost:8000/callback",
            scope="read",
            expires_at=utcnow() + timedelta(minutes=10),
        )

    @staticmethod
    def _make_request(extra_headers=None):
        """Build a real ``starlette.requests.Request`` for direct calls.

        ``token_endpoint`` is rate-limited (``@limiter.limit("30/minute")``)
        and slowapi's wrapper raises on non-Request objects, so direct
        invocation tests must pass a genuine Request built from an ASGI
        scope (same pattern as the VAPT-022 email-leak test below).
        """
        from starlette.requests import Request

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/oauth2/token",
            "raw_path": b"/oauth2/token",
            "query_string": b"",
            "headers": [(b"user-agent", b"TestAgent/1.0")] + list(extra_headers or []),
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
            "scheme": "http",
        }
        return Request(scope)

    @pytest.mark.asyncio
    async def test_confidential_client_requires_secret(self, oauth2_service):
        """C4: Confidential client MUST provide client_secret."""
        from fastapi import HTTPException

        from authglow.api.auth import token_endpoint

        auth_code = self._make_auth_code()
        auth_code_used = auth_code.model_copy(update={"used": False})

        mock_request = self._make_request()

        mock_storage = AsyncMock()
        mock_jwt = MagicMock()
        mock_rt_service = AsyncMock()

        mock_client = MagicMock()
        mock_client.is_confidential = True
        mock_client.is_active = True
        oauth2_service.client_storage = MagicMock()
        oauth2_service.client_storage.get_client = AsyncMock(return_value=mock_client)
        oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code_used)
        oauth2_service.verify_client = AsyncMock(return_value=True)

        with pytest.raises(HTTPException) as exc_info:
            await token_endpoint(
                request=mock_request,
                response=MagicMock(),
                grant_type="authorization_code",
                code=auth_code.code,
                redirect_uri=auth_code.redirect_uri,
                client_id=auth_code.client_id,
                client_secret=None,
                refresh_token=None,
                scope=None,
                code_verifier=None,
                storage=mock_storage,
                jwt_service=mock_jwt,
                oauth2_service=oauth2_service,
                refresh_token_service=mock_rt_service,
                claim_policy_service=MagicMock(
                    build_claims=AsyncMock(return_value={})
                ),
            )
        assert exc_info.value.status_code == 401
        # RFC 6749 §5.2 envelope: ``detail`` carries the flat wire body.
        detail = exc_info.value.detail
        assert detail["error"] == "invalid_client"
        assert "client authentication required" in detail["error_description"].lower()

    @pytest.mark.asyncio
    async def test_confidential_client_wrong_secret_rejected(self, oauth2_service):
        """C4: Confidential client with wrong secret must be rejected."""
        from fastapi import HTTPException

        from authglow.api.auth import token_endpoint

        auth_code = self._make_auth_code()
        auth_code_used = auth_code.model_copy(update={"used": False})

        mock_request = self._make_request()

        mock_storage = AsyncMock()
        mock_jwt = MagicMock()
        mock_rt_service = AsyncMock()

        mock_client = MagicMock()
        mock_client.is_confidential = True
        mock_client.is_active = True
        oauth2_service.client_storage = MagicMock()
        oauth2_service.client_storage.get_client = AsyncMock(return_value=mock_client)
        oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code_used)
        oauth2_service.verify_client = AsyncMock(return_value=False)

        with pytest.raises(HTTPException) as exc_info:
            await token_endpoint(
                request=mock_request,
                response=MagicMock(),
                grant_type="authorization_code",
                code=auth_code.code,
                redirect_uri=auth_code.redirect_uri,
                client_id=auth_code.client_id,
                client_secret="wrong-secret",
                refresh_token=None,
                scope=None,
                code_verifier=None,
                storage=mock_storage,
                jwt_service=mock_jwt,
                oauth2_service=oauth2_service,
                refresh_token_service=mock_rt_service,
                claim_policy_service=MagicMock(
                    build_claims=AsyncMock(return_value={})
                ),
            )
        assert exc_info.value.status_code == 401
        detail = exc_info.value.detail
        assert detail["error"] == "invalid_client"
        assert "invalid client credentials" in detail["error_description"].lower()

    @pytest.mark.asyncio
    async def test_client_id_mismatch_rejected(self, oauth2_service):
        """C4: client_id must match the authorization code's client_id."""
        from fastapi import HTTPException

        from authglow.api.auth import token_endpoint

        auth_code = self._make_auth_code(client_id="correct-client")
        auth_code_used = auth_code.model_copy(update={"used": False})

        mock_request = self._make_request()

        mock_storage = AsyncMock()
        mock_jwt = MagicMock()
        mock_rt_service = AsyncMock()

        oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code_used)

        with pytest.raises(HTTPException) as exc_info:
            await token_endpoint(
                request=mock_request,
                response=MagicMock(),
                grant_type="authorization_code",
                code=auth_code.code,
                redirect_uri=auth_code.redirect_uri,
                client_id="different-client",
                client_secret="secret",
                refresh_token=None,
                scope=None,
                code_verifier=None,
                storage=mock_storage,
                jwt_service=mock_jwt,
                oauth2_service=oauth2_service,
                refresh_token_service=mock_rt_service,
                claim_policy_service=MagicMock(
                    build_claims=AsyncMock(return_value={})
                ),
            )
        assert exc_info.value.status_code == 400
        detail = exc_info.value.detail
        assert detail["error"] == "invalid_grant"
        assert "client id mismatch" in detail["error_description"].lower()

    @pytest.mark.asyncio
    async def test_missing_client_id_rejected(self, oauth2_service):
        """C4: Missing client_id must be rejected."""
        from fastapi import HTTPException

        from authglow.api.auth import token_endpoint

        auth_code = self._make_auth_code()
        auth_code_used = auth_code.model_copy(update={"used": False})

        mock_request = self._make_request()

        oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code_used)

        mock_storage = AsyncMock()
        mock_jwt = MagicMock()
        mock_rt_service = AsyncMock()

        with pytest.raises(HTTPException) as exc_info:
            await token_endpoint(
                request=mock_request,
                response=MagicMock(),
                grant_type="authorization_code",
                code=auth_code.code,
                redirect_uri=auth_code.redirect_uri,
                client_id=None,
                client_secret=None,
                refresh_token=None,
                scope=None,
                code_verifier=None,
                storage=mock_storage,
                jwt_service=mock_jwt,
                oauth2_service=oauth2_service,
                refresh_token_service=mock_rt_service,
                claim_policy_service=MagicMock(
                    build_claims=AsyncMock(return_value={})
                ),
            )
        assert exc_info.value.status_code == 400
        detail = exc_info.value.detail
        assert detail["error"] == "invalid_request"
        assert "missing client_id" in detail["error_description"].lower()

    @pytest.mark.asyncio
    async def test_public_client_without_pkce_rejected(self, oauth2_service):
        """C4: An authorization code issued with a PKCE challenge cannot be
        exchanged without the matching ``code_verifier``.

        Note: global PKCE requiredness moved server-side to
        ``/api/oauth2/authorize`` (``enforce_pkce``); at the token endpoint
        the check is per-code: a challenge-bearing code MUST present the
        verifier (RFC 7636 §4.6).
        """
        from fastapi import HTTPException

        from authglow.api.auth import token_endpoint

        auth_code = self._make_auth_code()
        auth_code_pkce = auth_code.model_copy(
            update={
                "used": False,
                "code_challenge": "some-s256-challenge",
                "code_challenge_method": "S256",
            }
        )

        mock_request = self._make_request()

        mock_storage = AsyncMock()
        mock_jwt = MagicMock()
        mock_rt_service = AsyncMock()

        mock_client = MagicMock()
        mock_client.is_confidential = False
        mock_client.is_active = True
        oauth2_service.client_storage = MagicMock()
        oauth2_service.client_storage.get_client = AsyncMock(return_value=mock_client)
        oauth2_service.client_storage.is_grant_type_allowed = AsyncMock(return_value=True)
        oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code_pkce)
        oauth2_service.verify_client = AsyncMock(return_value=True)

        with pytest.raises(HTTPException) as exc_info:
            await token_endpoint(
                request=mock_request,
                response=MagicMock(),
                grant_type="authorization_code",
                code=auth_code.code,
                redirect_uri=auth_code.redirect_uri,
                client_id=auth_code.client_id,
                client_secret=None,
                refresh_token=None,
                scope=None,
                code_verifier=None,
                storage=mock_storage,
                jwt_service=mock_jwt,
                oauth2_service=oauth2_service,
                refresh_token_service=mock_rt_service,
                claim_policy_service=MagicMock(
                    build_claims=AsyncMock(return_value={})
                ),
            )
        assert exc_info.value.status_code == 400
        detail = exc_info.value.detail
        assert detail["error"] == "invalid_request"
        assert "code_verifier" in detail["error_description"].lower()

    @pytest.mark.asyncio
    async def test_basic_auth_credentials_extracted(self, oauth2_service):
        """C4: Client credentials from HTTP Basic Auth should be accepted."""
        import hashlib

        from authglow.api.auth import token_endpoint

        code_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        challenge_bytes = hashlib.sha256(code_verifier.encode()).digest()
        code_challenge = base64.urlsafe_b64encode(challenge_bytes).decode().rstrip("=")

        auth_code = self._make_auth_code()
        auth_code_pkce = auth_code.model_copy(
            update={
                "used": False,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )

        creds = base64.b64encode(b"test-client-id:test-client-secret")
        mock_request = self._make_request([(b"authorization", b"Basic " + creds)])

        mock_user = User(
            id="user-1",
            email="user@example.com",
            hashed_password=hash_password("TestP@ss123!"),
            is_active=True,
            scopes=["read"],
        )

        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=mock_user)
        mock_jwt = MagicMock()
        mock_jwt.create_token_response = MagicMock(return_value=MagicMock())
        # Audit metadata reads decode_token(...).jti — must be a real string.
        from datetime import timedelta as _td

        from authglow.core.datetime import utcnow as _utcnow
        from authglow.models.token import TokenData as _TokenData

        mock_jwt.decode_token = MagicMock(
            return_value=_TokenData(
                sub="user-1",
                email="user@example.com",
                scopes=["read"],
                token_type="access",
                exp=_utcnow() + _td(minutes=30),
                iat=_utcnow(),
                jti="basic-auth-jti",
            )
        )
        mock_rt_service = AsyncMock()
        mock_rt = MagicMock()
        mock_rt.token = "rt-token"
        mock_rt.scopes = ["read"]
        mock_rt_service.create_refresh_token = AsyncMock(return_value=mock_rt)

        mock_client = MagicMock()
        mock_client.is_confidential = True
        mock_client.is_active = True
        oauth2_service.client_storage = MagicMock()
        oauth2_service.client_storage.get_client = AsyncMock(return_value=mock_client)
        oauth2_service.client_storage.is_grant_type_allowed = AsyncMock(return_value=True)
        oauth2_service.client_storage.update_last_used = AsyncMock(return_value=None)
        oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code_pkce)
        oauth2_service.mark_code_as_used = AsyncMock(return_value=True)
        oauth2_service.verify_client = AsyncMock(return_value=True)
        oauth2_service.process_scopes = AsyncMock(return_value=["read"])

        # The direct call must supply every dependency the endpoint
        # would normally receive via Depends (audit included).
        audit_mock = MagicMock()
        audit_mock.log_event = AsyncMock()

        await token_endpoint(
            request=mock_request,
            response=MagicMock(),
            grant_type="authorization_code",
            code=auth_code_pkce.code,
            redirect_uri=auth_code_pkce.redirect_uri,
            client_id=None,
            client_secret=None,
            refresh_token=None,
            scope=None,
            code_verifier=code_verifier,
            storage=mock_storage,
            jwt_service=mock_jwt,
            oauth2_service=oauth2_service,
            refresh_token_service=mock_rt_service,
            claim_policy_service=MagicMock(
                build_claims=AsyncMock(return_value={})
            ),
            audit_service=audit_mock,
        )

        oauth2_service.verify_client.assert_called_once_with(
            "test-client-id", "test-client-secret", auth_method="client_secret_basic"
        )


class TestInviteUserSetPasswordLink:
    @pytest.fixture
    def _invite_app(self, test_settings, jwt_service):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.api.auth import get_user_storage, router
        from authglow.models.user import User
        from authglow.services.password import hash_password

        app = FastAPI()
        app.include_router(router)

        admin_user = User(
            id="admin-inviter",
            email="admin@test.com",
            hashed_password=hash_password("AdminP@ss123!"),
            is_active=True,
            scopes=["read", "write"],
            email_verified=True,
        )

        # The invite endpoint gates on the Authglow Administrator role
        # (RBAC-driven), so the inviter needs the assignment in the
        # per-test RBAC store.
        import asyncio

        from authglow.services.rbac import RBACService

        rbac = RBACService()
        role_id = asyncio.run(rbac.ensure_admin_role())
        asyncio.run(
            rbac.assign_role_to_user_idempotent(
                user_id=admin_user.id, role_id=role_id, actor_id=admin_user.id
            )
        )

        mock_storage = MagicMock()
        # Identity-aware: get_current_user resolves the caller from the
        # token ``sub``; returning the admin for ANY id would make the
        # RBAC role check (identity-based) meaningless.
        mock_storage.get_user = AsyncMock(
            side_effect=lambda uid: admin_user if uid == admin_user.id else None
        )
        mock_storage.get_user_by_email = AsyncMock(return_value=None)
        mock_storage.create_user = AsyncMock(side_effect=lambda user: user)

        mock_audit = MagicMock()
        mock_audit.log_event = AsyncMock()

        mock_api_key = MagicMock()
        mock_oauth2 = MagicMock()

        from authglow.api.auth import (
            get_api_key_service,
            get_audit_service,
            get_oauth2_service,
        )

        app.dependency_overrides[get_user_storage] = lambda: mock_storage
        app.dependency_overrides[get_api_key_service] = lambda: mock_api_key
        app.dependency_overrides[get_oauth2_service] = lambda: mock_oauth2
        app.dependency_overrides[get_audit_service] = lambda: mock_audit

        client = TestClient(app)
        client._mock_storage = mock_storage
        return client

    def test_invite_user_sends_set_password_link_not_temp_password(
        self, _invite_app, test_settings, jwt_service
    ):
        from unittest.mock import AsyncMock, MagicMock, patch

        from authglow.models.user import User
        from authglow.services.password import hash_password

        invited_user = User(
            id="invited-user-001",
            email="invited@test.com",
            hashed_password=hash_password("placeholder"),
            first_name="Invited",
            last_name="User",
            is_active=True,
            scopes=["read"],
            is_invited=True,
            email_verified=False,
        )

        mock_storage = MagicMock()
        mock_storage.get_user = AsyncMock(return_value=invited_user)
        mock_storage.get_user_by_email = AsyncMock(return_value=None)
        mock_storage.create_user = AsyncMock(return_value=invited_user)

        mock_verification = MagicMock()
        mock_verification.create_verification_token = AsyncMock(
            return_value=MagicMock(verification_code="ABCD-EFGH-JKMN")
        )

        captured_context = {}

        async def capture_send_template(**kwargs):
            for k, v in kwargs.get("context", {}).items():
                captured_context[k] = v

        mock_email = MagicMock()
        mock_email.send_template = AsyncMock(side_effect=capture_send_template)

        admin_user = User(
            id="admin-inviter",
            email="admin@test.com",
            hashed_password=hash_password("AdminP@ss123!"),
            is_active=True,
            scopes=["read", "write", "admin"],
            email_verified=True,
        )

        token = jwt_service.create_access_token(
            user_id=admin_user.id,
            email=admin_user.email,
            scopes=admin_user.scopes,
        )

        with (
            patch(
                "authglow.api.auth.EmailVerificationService",
                return_value=mock_verification,
            ),
            patch(
                "authglow.api.auth.get_email_service",
                return_value=mock_email,
            ),
            patch(
                "authglow.api.auth.get_user_storage",
                return_value=mock_storage,
            ),
        ):
            response = _invite_app.post(
                "/api/users/invite",
                json={
                    "email": "invited@test.com",
                    "first_name": "Invited",
                    "last_name": "User",
                    "scopes": ["read"],
                },
                headers={"Authorization": f"Bearer {token}"},
            )

        assert response.status_code == 201
        assert "set_password_url" in captured_context, (
            "invite_user must include set_password_url in email context"
        )
        assert "temp_password" not in captured_context, (
            "invite_user must NOT include temp_password in email context"
        )
        # VAPT-022: set_password_url must be a CLEAN URL with no token
        # query string. The reset_code is rendered in the email body.
        set_password_url = captured_context.get("set_password_url", "")
        assert "token=" not in set_password_url, (
            f"set_password_url must NOT contain a token query string (VAPT-022): {set_password_url!r}"
        )
        assert set_password_url.endswith("/auth/reset-password"), (
            f"set_password_url must be the bare set-password page: {set_password_url!r}"
        )
        assert "reset_code" in captured_context, (
            "invite_user must include reset_code in email context (VAPT-022)"
        )
        # Note: the mock at the start of this test patches
        # PasswordResetService only on the email service path, so the
        # real service generates the code. We just assert the field is
        # present and well-formed (XXXX-XXXX-XXXX).
        code = captured_context["reset_code"]
        assert len(code) == 14, f"reset_code must be 14 chars: {code!r}"
        assert code[4] == "-" and code[9] == "-", f"reset_code must be XXXX-XXXX-XXXX: {code!r}"

    def test_invited_user_gets_password_reset_token(self, _invite_app, test_settings, jwt_service):
        from unittest.mock import AsyncMock, MagicMock, patch
        from uuid import uuid4

        user_id = str(uuid4())
        email_addr = "invited-flow@test.com"

        from authglow.models.user import User
        from authglow.services.password import hash_password

        invited_user = User(
            id=user_id,
            email=email_addr,
            hashed_password=hash_password("placeholder"),
            first_name="Flow",
            last_name="Test",
            is_active=True,
            scopes=["read"],
            is_invited=True,
            email_verified=True,
        )

        admin_user = User(
            id="admin-inviter",
            email="admin@test.com",
            hashed_password=hash_password("AdminP@ss123!"),
            is_active=True,
            scopes=["read", "write"],
            email_verified=True,
        )

        async def _mock_get_user(uid):
            if uid == admin_user.id:
                return admin_user
            if uid == user_id:
                return invited_user
            return None

        _invite_app._mock_storage.get_user = AsyncMock(side_effect=_mock_get_user)
        _invite_app._mock_storage.create_user = AsyncMock(return_value=invited_user)

        mock_verification = MagicMock()
        mock_verification.create_verification_token = AsyncMock(
            return_value=MagicMock(verification_code="WXYZ-QRST-2345")
        )

        captured_set_password_url = {}

        async def capture_send_template(**kwargs):
            ctx = kwargs.get("context", {})
            captured_set_password_url["url"] = ctx.get("set_password_url", "")

        mock_email = MagicMock()
        mock_email.send_template = AsyncMock(side_effect=capture_send_template)

        from datetime import timedelta

        from authglow.core.datetime import utcnow
        from authglow.models.password_reset import PasswordResetToken

        mock_reset_plaintext = "reset-plaintext-token-for-test"
        mock_reset_token = PasswordResetToken(
            token_lookup="test-reset-lookup",
            user_id=user_id,
            email=email_addr,
            token_hash="$2b$12$hashplaceholder...",
            expires_at=utcnow() + timedelta(minutes=1440),
        )

        mock_reset_service = MagicMock()
        mock_reset_service.create_reset_token = AsyncMock(
            return_value=(mock_reset_token, mock_reset_plaintext, "ABCD-EFGH-JKLM")
        )

        admin_token = jwt_service.create_access_token(
            user_id=admin_user.id,
            email=admin_user.email,
            scopes=admin_user.scopes,
        )

        with (
            patch(
                "authglow.api.auth.EmailVerificationService",
                return_value=mock_verification,
            ),
            patch(
                "authglow.api.auth.get_email_service",
                return_value=mock_email,
            ),
            patch(
                "authglow.api.auth.PasswordResetService",
                return_value=mock_reset_service,
            ),
        ):
            response = _invite_app.post(
                "/api/users/invite",
                json={
                    "email": email_addr,
                    "first_name": "Flow",
                    "last_name": "Test",
                    "scopes": ["read"],
                },
                headers={"Authorization": f"Bearer {admin_token}"},
            )

        assert response.status_code == 201

        set_password_url = captured_set_password_url.get("url", "")
        # VAPT-022: set_password_url must be a CLEAN URL — the bearer
        # token is never embedded; the human-friendly reset_code is in
        # the email body.
        assert "token=" not in set_password_url, (
            f"set_password_url must NOT contain the reset plaintext token (VAPT-022): {set_password_url!r}"
        )
        assert set_password_url.endswith("/auth/reset-password"), (
            f"set_password_url must be the bare set-password page: {set_password_url!r}"
        )
        assert mock_reset_plaintext not in set_password_url, (
            "set_password_url must not leak the plaintext bearer token"
        )

        mock_reset_service.create_reset_token.assert_awaited_once_with(
            user_id=user_id,
            email=email_addr,
            expires_in_minutes=1440,
        )

    def test_invite_user_requires_admin_role(self, _invite_app, jwt_service):
        from authglow.models.user import User
        from authglow.services.password import hash_password

        non_admin = User(
            id="regular-user",
            email="user@test.com",
            hashed_password=hash_password("UserP@ss123!"),
            is_active=True,
            scopes=["read"],
            email_verified=True,
        )

        # Resolve the non-admin for the token's ``sub`` so the RBAC
        # role check sees the actual caller (no Administrator role).
        _invite_app._mock_storage.get_user = AsyncMock(return_value=non_admin)

        token = jwt_service.create_access_token(
            user_id=non_admin.id,
            email=non_admin.email,
            scopes=non_admin.scopes,
        )

        response = _invite_app.post(
            "/api/users/invite",
            json={
                "email": "invited@test.com",
                "first_name": "Test",
                "last_name": "User",
                "scopes": ["read"],
            },
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 403


class TestVerificationEmailNoTokenInUrl:
    def test_send_verification_email_sends_code_not_url(self, test_settings):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch

        from authglow.models.user import User
        from authglow.services.email_verification import EmailVerificationService
        from authglow.services.password import hash_password

        user = User(
            id="verify-email-user",
            email="verify@test.com",
            hashed_password=hash_password("TestP@ss123!"),
            is_active=True,
            email_verified=False,
            scopes=["read"],
        )

        captured_context = {}

        async def capture_send_template(**kwargs):
            ctx = kwargs.get("context", {})
            for k, v in ctx.items():
                captured_context[k] = v
            return MagicMock(success=True)

        mock_email = MagicMock()
        mock_email.send_template = AsyncMock(side_effect=capture_send_template)

        async def _run():
            with patch(
                "authglow.services.email_verification.get_email_service",
                return_value=mock_email,
            ):
                svc = EmailVerificationService()
                result = await svc.send_verification_email(user, "test-verification-token")
            return result

        result = asyncio.run(_run())

        assert result is True

        assert "verification_code" in captured_context, (
            "send_verification_email must include verification_code"
        )
        assert captured_context["verification_code"] == "test-verification-token", (
            "verification_code must be the plaintext token"
        )
        assert "verification_url" not in captured_context, (
            "send_verification_email must NOT include verification_url with token"
        )
        assert "verify_page_url" in captured_context, (
            "send_verification_email must include verify_page_url"
        )
        assert "token=" not in captured_context.get("verify_page_url", ""), (
            "verify_page_url must NOT contain the token"
        )


class TestPasswordResetEmailNoTokenInUrl:
    """VAPT-022 — the password reset email must NOT embed the bearer
    plaintext token in any URL. The token is replaced by a human-friendly
    ``reset_code`` rendered in the email body; the link in the email
    points to a clean ``reset_page_url`` with no query string carrying
    the token.
    """

    def test_reset_email_context_uses_code_not_url_token(self, test_settings):
        import asyncio

        from fastapi import Request

        from authglow.api.password_reset import request_password_reset
        from authglow.models.user import User

        user = User(
            id="reset-email-user",
            email="reset-target@test.com",
            hashed_password=hash_password("TestP@ss123!"),
            is_active=True,
            email_verified=True,
            first_name="Reset",
            scopes=["read"],
        )

        captured_context: dict = {}

        async def capture_send_template(**kwargs):
            ctx = kwargs.get("context", {})
            for k, v in ctx.items():
                captured_context[k] = v
            return MagicMock(success=True)

        mock_email = MagicMock()
        mock_email.send_template = AsyncMock(side_effect=capture_send_template)

        mock_user_storage = MagicMock()
        mock_user_storage.get_user_by_email = AsyncMock(return_value=user)

        mock_reset_service = MagicMock()
        mock_reset_service.revoke_user_tokens = AsyncMock(return_value=0)

        fake_token = type("Tok", (), {})()
        fake_token.token_id = "tok-id-1"
        # 32-byte base64 plaintext, 43 chars (mimics tokens.token_urlsafe(32))
        fake_plaintext = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"  # 43 chars
        fake_code = "ABCD-EFGH-JKLM"
        mock_reset_service.create_reset_token = AsyncMock(
            return_value=(fake_token, fake_plaintext, fake_code)
        )

        mock_audit = MagicMock()
        mock_audit.log_event = AsyncMock()

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/password/reset/request",
            "raw_path": b"/api/password/reset/request",
            "query_string": b"",
            "headers": [(b"user-agent", b"TestAgent/1.0")],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
            "scheme": "http",
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        request = Request(scope, receive)
        reset_request = type("R", (), {"email": "reset-target@test.com"})()

        async def _run():
            with patch(
                "authglow.api.password_reset.get_email_service",
                return_value=mock_email,
            ):
                result = await request_password_reset(
                    request=request,
                    reset_request=reset_request,
                    reset_service=mock_reset_service,
                    user_storage=mock_user_storage,
                    audit_service=mock_audit,
                    email_service=mock_email,
                )
            return result

        asyncio.run(_run())

        # The plaintext bearer token must NEVER appear in the email context.
        for key, value in captured_context.items():
            assert fake_plaintext not in str(value), (
                f"reset_email context[{key!r}] leaked the plaintext token"
            )

        # The legacy ``reset_url`` (with ?token=) must NOT be sent.
        assert "reset_url" not in captured_context, (
            "reset_url must not be present in the email context (VAPT-022)"
        )
        assert "token=" not in str(captured_context), (
            "no field in the email context may contain 'token=' (VAPT-022)"
        )

        # The new fields must be present and clean.
        assert "reset_page_url" in captured_context, (
            "reset_page_url must be present in the email context"
        )
        assert "reset_code" in captured_context, "reset_code must be present in the email context"
        assert captured_context["reset_code"] == fake_code
        assert fake_plaintext not in captured_context["reset_page_url"]
        assert "token=" not in captured_context["reset_page_url"]
        assert captured_context["reset_page_url"].endswith("/auth/reset-password")
