"""Authentication API endpoints."""

from fastapi import APIRouter, status

from authglow.api.account import invite_user, register_user
from authglow.api.auth_public import (
    csrf_token_endpoint,
    first_party_oidc_config,
    list_available_scopes,
)
from authglow.api.oauth_authorize import authorize_post
from authglow.api.oauth_helpers import (
    _MAX_STATE_LEN as _MAX_STATE_LEN,
)
from authglow.api.oauth_helpers import (
    _MIN_STATE_LEN as _MIN_STATE_LEN,
)
from authglow.api.oauth_helpers import (
    _STATE_OK as _STATE_OK,
)
from authglow.api.oauth_helpers import (
    _build_oauth_redirect as _build_oauth_redirect,
)
from authglow.api.oauth_helpers import (
    _clear_auth_cookies as _clear_auth_cookies,
)
from authglow.api.oauth_helpers import (
    _cookie_kwargs as _cookie_kwargs,
)
from authglow.api.oauth_helpers import (
    _extract_basic_auth as _extract_basic_auth,
)
from authglow.api.oauth_helpers import (
    _extract_bearer_auth as _extract_bearer_auth,
)
from authglow.api.oauth_helpers import (
    _first_party_oauth_client as _first_party_oauth_client,
)
from authglow.api.oauth_helpers import (
    _oauth_error_redirect as _oauth_error_redirect,
)
from authglow.api.oauth_helpers import (
    _set_auth_cookies as _set_auth_cookies,
)
from authglow.api.oauth_helpers import (
    _suspension_detail as _suspension_detail,
)
from authglow.api.oauth_helpers import (
    _validate_state as _validate_state,
)
from authglow.api.oauth_shared import (
    FIRST_PARTY_BROWSER_CLIENT_ID,
    UserStorage,
    get_api_key_service,
    get_audit_service,
    get_current_user,
    get_mfa_service,
    get_oauth2_service,
    get_optional_user,
    get_par_service,
    get_password_validator,
    get_session_service,
    get_user_storage,
    oauth2_scheme,
)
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
from authglow.core.jwt_singleton import get_jwt_service as get_jwt_service
from authglow.models.token import Token
from authglow.models.user import (
    UserResponse,
)

# Re-exported for the other routers and for the test modules that still reach
# these through ``authglow.api.auth``.
__all__ = [
    "FIRST_PARTY_BROWSER_CLIENT_ID",
    "UserStorage",
    "cookie_logout",
    "cookie_refresh",
    "csrf_token_endpoint",
    "exchange_api_key_for_token",
    "first_party_oidc_config",
    "get_api_key_service",
    "get_audit_service",
    "get_current_user",
    "get_jwt_service",
    "get_mfa_service",
    "get_my_token",
    "get_oauth2_service",
    "get_optional_user",
    "get_par_service",
    "get_password_validator",
    "get_session_service",
    "get_user_storage",
    "invite_user",
    "list_available_scopes",
    "oauth2_mfa_verify",
    "oauth2_scheme",
    "read_users_me",
    "register_user",
    "token_endpoint",
]

router = APIRouter(tags=["Authentication"])
router.add_api_route("/api/oauth2/authorize", authorize_post, methods=["POST"])


# OAuth2 Authorization Code Flow Endpoints


# Public SPA endpoints live in ``api/auth_public.py`` (mounted flat).
router.add_api_route("/api/oauth2/csrf-token", csrf_token_endpoint, methods=["GET"])
router.add_api_route("/api/auth/oidc/config", first_party_oidc_config, methods=["GET"])
router.add_api_route("/api/scopes", list_available_scopes, methods=["GET"])


# Token endpoints live in ``api/oauth_token.py``. They are mounted with
# ``add_api_route`` (not ``include_router``) so ``auth.router`` stays flat
# for the route introspection the tests rely on.
router.add_api_route("/oauth2/token", token_endpoint, methods=["POST"], response_model=Token)
router.add_api_route("/api/token/api-key", exchange_api_key_for_token, methods=["POST"])


# Cookie-session endpoints live in ``api/session.py`` (mounted flat).
router.add_api_route("/api/auth/refresh", cookie_refresh, methods=["POST"])
router.add_api_route("/api/auth/logout", cookie_logout, methods=["POST"])


# Account endpoints live in ``api/account.py`` (mounted flat).
router.add_api_route(
    "/api/users/invite",
    invite_user,
    methods=["POST"],
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)


router.add_api_route("/oauth2/mfa-verify", oauth2_mfa_verify, methods=["POST"])


router.add_api_route("/api/users/me", read_users_me, methods=["GET"], response_model=UserResponse)
router.add_api_route("/api/auth/my-token", get_my_token, methods=["GET"])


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
