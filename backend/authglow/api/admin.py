"""Admin portal API endpoints (aggregator)."""

from fastapi import APIRouter

from authglow.api.admin_consents import (
    get_oauth_consents_admin as get_oauth_consents_admin,
)
from authglow.api.admin_consents import (
    revoke_consent_admin as revoke_consent_admin,
)
from authglow.api.admin_consents import (
    router as consents_router,
)
from authglow.api.admin_device import (
    list_device_authorizations as list_device_authorizations,
)
from authglow.api.admin_device import (
    revoke_device_authorization as revoke_device_authorization,
)
from authglow.api.admin_device import (
    router as device_router,
)
from authglow.api.admin_helpers import (
    require_administrator as require_administrator,
)
from authglow.api.admin_helpers import (
    require_user_with_permission as require_user_with_permission,
)
from authglow.api.admin_helpers import (
    user_has_admin_role as user_has_admin_role,
)
from authglow.api.admin_helpers import (
    user_has_any_permission as user_has_any_permission,
)
from authglow.api.admin_helpers import (
    user_has_permission as user_has_permission,
)
from authglow.api.admin_keys import (
    JwkRotateChallenge as JwkRotateChallenge,
)
from authglow.api.admin_keys import (
    JwkRotateConfirm as JwkRotateConfirm,
)
from authglow.api.admin_keys import (
    get_jwk_keys as get_jwk_keys,
)
from authglow.api.admin_keys import (
    request_rotate_jwk_keys_challenge as request_rotate_jwk_keys_challenge,
)
from authglow.api.admin_keys import (
    revoke_jwk_key as revoke_jwk_key,
)
from authglow.api.admin_keys import (
    rotate_jwk_keys as rotate_jwk_keys,
)
from authglow.api.admin_keys import (
    router as keys_router,
)
from authglow.api.admin_services import (
    UserStorage as UserStorage,
)
from authglow.api.admin_services import (
    get_audit_service as get_audit_service,
)
from authglow.api.admin_services import (
    get_mfa_service as get_mfa_service,
)
from authglow.api.admin_services import (
    get_passkey_service as get_passkey_service,
)
from authglow.api.admin_services import (
    get_user_storage as get_user_storage,
)
from authglow.api.admin_sessions import (
    cleanup_expired_sessions as cleanup_expired_sessions,
)
from authglow.api.admin_sessions import (
    get_active_sessions as get_active_sessions,
)
from authglow.api.admin_sessions import (
    get_user_sessions as get_user_sessions,
)
from authglow.api.admin_sessions import (
    revoke_all_user_sessions as revoke_all_user_sessions,
)
from authglow.api.admin_sessions import (
    revoke_refresh_token_admin as revoke_refresh_token_admin,
)
from authglow.api.admin_sessions import (
    router as sessions_router,
)
from authglow.api.admin_stats import (
    get_dashboard_stats as get_dashboard_stats,
)
from authglow.api.admin_stats import (
    router as stats_router,
)
from authglow.api.admin_users import (
    bulk_user_operation as bulk_user_operation,
)
from authglow.api.admin_users import (
    create_user as create_user,
)
from authglow.api.admin_users import (
    delete_user as delete_user,
)
from authglow.api.admin_users import (
    delete_user_passkey as delete_user_passkey,
)
from authglow.api.admin_users import (
    disable_user_mfa as disable_user_mfa,
)
from authglow.api.admin_users import (
    expire_user_password as expire_user_password,
)
from authglow.api.admin_users import (
    export_user_data as export_user_data,
)
from authglow.api.admin_users import (
    get_user_admin_actions as get_user_admin_actions,
)
from authglow.api.admin_users import (
    get_user_detail as get_user_detail,
)
from authglow.api.admin_users import (
    get_user_login_history as get_user_login_history,
)
from authglow.api.admin_users import (
    get_user_oauth_consents as get_user_oauth_consents,
)
from authglow.api.admin_users import (
    get_user_passkey_count as get_user_passkey_count,
)
from authglow.api.admin_users import (
    get_user_passkeys_list as get_user_passkeys_list,
)
from authglow.api.admin_users import (
    get_user_security_events as get_user_security_events,
)
from authglow.api.admin_users import (
    list_users_admin as list_users_admin,
)
from authglow.api.admin_users import (
    regenerate_user_backup_codes as regenerate_user_backup_codes,
)
from authglow.api.admin_users import (
    reset_failed_attempts as reset_failed_attempts,
)
from authglow.api.admin_users import (
    reset_user_mfa as reset_user_mfa,
)
from authglow.api.admin_users import (
    router as users_router,
)
from authglow.api.admin_users import (
    search_users as search_users,
)
from authglow.api.admin_users import (
    send_password_reset as send_password_reset,
)
from authglow.api.admin_users import (
    set_user_password as set_user_password,
)
from authglow.api.admin_users import (
    suspend_user as suspend_user,
)
from authglow.api.admin_users import (
    unlock_user_account as unlock_user_account,
)
from authglow.api.admin_users import (
    unsuspend_user as unsuspend_user,
)
from authglow.api.admin_users import (
    update_user as update_user,
)
from authglow.core.rate_limit import limiter as limiter

router = APIRouter()
router.include_router(stats_router, tags=["Admin"])
router.include_router(users_router, tags=["Admin"])
router.include_router(sessions_router, tags=["Admin"])
router.include_router(consents_router, tags=["Admin"])
router.include_router(keys_router, tags=["Admin"])
router.include_router(device_router, tags=["Admin"])
