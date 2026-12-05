"""Authorization helpers for the admin routers.

RBAC gates and permission dependencies shared by the admin endpoints.
Kept out of ``api/admin.py`` so the router file stays focused on
handlers.
"""

from typing import Any, List, Optional, Union

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from authglow.api.auth import get_current_user
from authglow.core.permissions import PermissionChecker
from authglow.models.rbac import ADMIN_ROLE_NAME
from authglow.models.user import User
from authglow.services.rbac import RBACService


async def require_administrator(current_user: User = Depends(get_current_user)) -> User:
    """Require the caller to hold the ``Authglow Administrator`` role.

    Admin gating is RBAC-driven only. The OAuth ``admin`` scope is
    ignored — it does not grant admin access (and is rejected at
    ingestion, see ``core.scopes.RESERVED_SCOPE_TOKENS``).
    """
    if not await RBACService().user_has_role(current_user.id, ADMIN_ROLE_NAME):
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


async def user_has_admin_role(user_id: str) -> bool:
    """Return ``True`` if *user_id* currently holds the
    ``Authglow Administrator`` role.

    Helper for compound ownership/admin checks that do not fit the
    :func:`require_administrator` dependency pattern.
    """
    return await RBACService().user_has_role(user_id, ADMIN_ROLE_NAME)


async def user_has_permission(user_id: str, permission: str) -> bool:
    """Return ``True`` if *user_id* holds *permission* (via any role).

    Helper for permission checks that do not fit the
    :func:`require_permission <authglow.core.permissions.require_permission>`
    dependency pattern (e.g. compound ownership checks).
    """
    return await RBACService().user_has_permission(user_id, permission)


async def user_has_any_permission(user_id: str, permissions: List[str]) -> bool:
    """Return ``True`` if *user_id* holds at least one of *permissions*.

    Used for read endpoints visible to both area managers and
    view-only (``admin.read``) operators.
    """
    return await RBACService().user_has_any_permission(user_id, permissions)


_security = HTTPBearer(auto_error=False)


def require_user_with_permission(
    permission: Union[str, List[str]],
) -> Any:
    """User-returning variant of :func:`require_permission
    <authglow.core.permissions.require_permission>`.

    Most admin endpoints need the full ``User`` (audit fields, scopes)
    in addition to the gate. The shared :class:`PermissionChecker`
    performs the actual check (identical bypass semantics); the
    already-resolved ``User`` from :func:`get_current_user` is then
    returned.
    """

    async def dep(
        request: Request,
        credentials: Optional[HTTPAuthorizationCredentials] = Depends(_security),
        current_user: User = Depends(get_current_user),
    ) -> User:
        checker = PermissionChecker(
            required_permissions=[permission]
            if isinstance(permission, str)
            else list(permission)
        )
        await checker(request, credentials)
        return current_user

    return Depends(dep)
