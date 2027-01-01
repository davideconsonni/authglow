"""Authentication router aggregator.

The handlers live in their own modules (CLEAN-07):

- ``api/oauth_authorize.py`` — ``POST /api/oauth2/authorize``
- ``api/auth_public.py`` — CSRF token, first-party OIDC config, scopes
- ``api/oauth_token.py`` — token endpoint, API-key exchange, MFA verify
- ``api/session.py`` — cookie refresh/logout, ``/me``, my-token
- ``api/account.py`` — invite and self-registration

``main.py`` and the tests import this module for ``router`` only; every other
symbol lives where it is implemented.
"""

from fastapi import APIRouter, status

from authglow.api.account import invite_user, register_user
from authglow.api.auth_public import (
    csrf_token_endpoint,
    first_party_oidc_config,
    list_available_scopes,
)
from authglow.api.oauth_authorize import authorize_post
from authglow.api.oauth_token import (
    exchange_api_key_for_token,
    oauth2_mfa_verify,
    token_endpoint,
)
from authglow.api.session import (
    cookie_logout,
    cookie_refresh,
    get_my_token,
    read_users_me,
)
from authglow.models.token import Token
from authglow.models.user import UserResponse

router = APIRouter(tags=["Authentication"])

# Authorization Code flow
router.add_api_route("/api/oauth2/authorize", authorize_post, methods=["POST"], response_model=None)

# Public SPA endpoints
router.add_api_route("/api/oauth2/csrf-token", csrf_token_endpoint, methods=["GET"])
router.add_api_route(
    "/api/auth/oidc/config", first_party_oidc_config, methods=["GET"], response_model=None
)
router.add_api_route("/api/scopes", list_available_scopes, methods=["GET"], response_model=None)

# Token endpoints
router.add_api_route(
    "/oauth2/token",
    token_endpoint,
    methods=["POST"],
    response_model=Token,
    response_model_exclude_none=True,
)
router.add_api_route(
    "/api/token/api-key", exchange_api_key_for_token, methods=["POST"], response_model=None
)

# Cookie sessions
router.add_api_route("/api/auth/refresh", cookie_refresh, methods=["POST"], response_model=None)
router.add_api_route("/api/auth/logout", cookie_logout, methods=["POST"], response_model=None)

# Account
router.add_api_route(
    "/api/users/invite",
    invite_user,
    methods=["POST"],
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)

router.add_api_route("/oauth2/mfa-verify", oauth2_mfa_verify, methods=["POST"], response_model=None)

router.add_api_route("/api/users/me", read_users_me, methods=["GET"], response_model=UserResponse)
router.add_api_route("/api/auth/my-token", get_my_token, methods=["GET"], response_model=None)

router.add_api_route(
    "/api/users",
    register_user,
    methods=["POST"],
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)

# NOTE: the legacy admin-scoped ``GET /api/users`` list endpoint was removed
# (Fase 7 cleanup) — ``GET /api/admin/users`` supersedes it with filtering
# and pagination. The path now 404s like any unknown route.
