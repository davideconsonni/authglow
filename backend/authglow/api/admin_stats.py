"""Admin dashboard statistics endpoints."""

from fastapi import APIRouter, Depends

from authglow.api.admin_helpers import (
    require_administrator as require_administrator,
)
from authglow.api.admin_helpers import (
    require_user_with_permission,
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
from authglow.api.admin_services import (
    UserStorage,
    get_user_storage,
)
from authglow.models.admin import (
    DashboardStats,
)
from authglow.models.user import User

router = APIRouter(prefix="/api/admin")


@router.get("/stats", response_model=DashboardStats)
async def get_dashboard_stats(
    current_user: User = require_user_with_permission("admin.read"),
    storage: UserStorage = Depends(get_user_storage),
) -> DashboardStats:
    """Get dashboard statistics."""
    stats = await storage.get_user_stats()
    total_users = stats["total"]

    mfa_percentage = (stats["mfa"] / total_users * 100) if total_users > 0 else 0

    return DashboardStats(
        total_users=total_users,
        active_users=stats["active"],
        inactive_users=stats["inactive"],
        users_with_mfa=stats["mfa"],
        mfa_percentage=round(mfa_percentage, 2),
        new_users_today=stats["new_today"],
        new_users_this_week=stats["new_week"],
        new_users_this_month=stats["new_month"],
    )
