"""AuthGlow's own APIs accept only access tokens minted for AuthGlow.

ID tokens and access tokens issued to other OAuth clients must not
authenticate an API call or a browser session, even when their subject
is an administrator.
"""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api import oauth_authorize, rbac
from authglow.core import permissions
from authglow.models.rbac import ADMIN_ROLE_NAME, UserRole
from authglow.models.user import User
from authglow.services.jwt import INTERNAL_AUDIENCE, JWTService
from authglow.services.rbac import RBACService
from authglow.services.user import UserService

THIRD_PARTY = "some-third-party-app"


@pytest.fixture
async def admin(test_settings, monkeypatch):
    monkeypatch.setattr(permissions, "get_settings", lambda: test_settings)
    user = User(id="admin-1", email="admin@example.com", hashed_password="x", is_active=True)
    await UserService().create_user(user)
    service = RBACService()
    await service.initialize_defaults()
    role = await service.get_role_by_name(ADMIN_ROLE_NAME)
    await service.assign_role_to_user(
        UserRole(user_id=user.id, role_id=role.role_id, assigned_by="test")
    )
    return user


def _token(jwt: JWTService, kind: str, user: User, first_party: str) -> str:
    if kind in ("third_party_id_token", "first_party_id_token"):
        return jwt.create_id_token(
            user_id=user.id,
            client_id=THIRD_PARTY if kind.startswith("third") else first_party,
            user_claims={"email": user.email},
            scopes=["openid", "email"],
        )
    if kind == "mfa_session":
        return jwt.create_mfa_session_token(user.id, user.email)
    if kind == "legacy_client_credentials":
        # Legacy client_credentials: aud=authglow-internal + client_id claim
        # (spec §3.5/§3.6 — distinguishable from internal session tokens).
        return jwt.create_access_token(
            user.id,
            user.email,
            ["openid"],
            audience=INTERNAL_AUDIENCE,
            client_id=THIRD_PARTY,
        )
    if kind == "bound_client_credentials":
        return jwt.create_access_token(
            user.id,
            user.email,
            ["mcp:tools"],
            audience="https://mcp.example.com/mcp",
            azp=THIRD_PARTY,
            typ="at+jwt",
            client_id=THIRD_PARTY,
            include_email=False,
        )
    audience = {
        "internal": INTERNAL_AUDIENCE,
        "first_party": first_party,
        "third_party": THIRD_PARTY,
    }[kind]
    return jwt.create_access_token(user.id, user.email, ["openid"], audience=audience)


CASES = [
    ("internal", True),
    ("first_party", True),
    ("third_party", False),
    ("third_party_id_token", False),
    ("first_party_id_token", False),
    ("mfa_session", False),
    # All client_credentials tokens — legacy and resource-bound — are
    # rejected by AuthGlow's own internal API gate.
    ("legacy_client_credentials", False),
    ("bound_client_credentials", False),
]


@pytest.mark.parametrize(("kind", "allowed"), CASES)
async def test_admin_api(admin, test_settings, kind, allowed):
    token = _token(await JWTService.new(), kind, admin, test_settings.oauth2_client_id)
    app = FastAPI()
    app.include_router(rbac.router)
    with TestClient(app) as client:
        response = client.get("/api/rbac/roles", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == (200 if allowed else 401)


@pytest.mark.parametrize(("kind", "allowed"), CASES)
async def test_browser_session(admin, test_settings, kind, allowed):
    token = _token(await JWTService.new(), kind, admin, test_settings.oauth2_client_id)

    request = SimpleNamespace(cookies={test_settings.auth_cookie_access_name: token})

    user, _, _ = await oauth_authorize._session_user(
        request, test_settings, UserService(), frozenset()
    )
    assert (user is not None) is allowed
