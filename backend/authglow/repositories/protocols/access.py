"""RBAC, API keys and claim policy contracts.

Part of :mod:`authglow.repositories.protocols`; the package
__init__ re-exports everything so callers keep one import site.
"""

from typing import List, Optional, Protocol, runtime_checkable

from authglow.models.api_key import APIKey
from authglow.models.api_key_claim_policy import APIKeyClaimPolicy
from authglow.models.claim_policy import ClientClaimPolicy
from authglow.models.rbac import Permission, Role, UserRole


@runtime_checkable
class PermissionRepository(Protocol):
    """Persistence for RBAC permissions."""

    async def create(self, permission: Permission) -> None:
        """Persist a new permission."""

    async def get_by_id(self, permission_id: str) -> Optional[Permission]:
        """Return the permission, or ``None``."""

    async def get_by_name(self, name: str) -> Optional[Permission]:
        """Return the permission with the given name, or ``None``."""

    async def delete(self, permission_id: str) -> bool:
        """Remove the permission. Returns ``True`` if it existed."""

    async def list(self) -> List[Permission]:
        """Return every permission, sorted by name."""


@runtime_checkable
class RoleRepository(Protocol):
    """Persistence for RBAC roles."""

    async def create(self, role: Role) -> None:
        """Persist a new role."""

    async def get_by_id(self, role_id: str) -> Optional[Role]:
        """Return the role, or ``None``."""

    async def get_by_name(self, name: str) -> Optional[Role]:
        """Return the role with the given name, or ``None``."""

    async def update(self, role: Role) -> None:
        """Persist changes."""

    async def delete(self, role_id: str) -> bool:
        """Remove the role. Returns ``True`` if it existed. The
        service layer is responsible for refusing to delete system
        roles."""

    async def list(self) -> List[Role]:
        """Return every role, sorted by name."""


@runtime_checkable
class UserRoleRepository(Protocol):
    """Persistence for user <-> role assignments."""

    async def assign(self, user_role: UserRole) -> None:
        """Persist a new assignment."""

    async def get_by_id(self, assignment_id: str) -> Optional[UserRole]:
        """Return the assignment, or ``None``."""

    async def find_assignment(self, user_id: str, role_id: str) -> Optional[UserRole]:
        """Return the first assignment matching ``(user_id, role_id)``,
        or ``None``. Used by ``remove_role_from_user`` to find the
        assignment_id to delete."""

    async def remove(self, assignment_id: str) -> bool:
        """Remove the assignment by its ``assignment_id``. Returns
        ``True`` if it existed."""

    async def list_for_user(self, user_id: str) -> List[UserRole]:
        """Return every non-expired assignment for the user."""


@runtime_checkable
class APIKeyRepository(Protocol):
    """Persistence for API keys (bcrypt-hashed at rest).

    The File backend maintains a secondary index keyed by the
    12-character key prefix to enable O(1) lookup on validation.
    Backends with native indexes (SQL) implement the three
    ``load/add/remove`` helpers via a native unique key on
    ``key_prefix``; they may no-op ``add`` / ``remove`` and use
    a native query for ``load``.
    """

    async def create(self, key: APIKey) -> None:
        """Persist a new API key."""

    async def get_by_id(self, key_id: str) -> Optional[APIKey]:
        """Return the key, or ``None``."""

    async def get_by_prefix(self, prefix: str) -> List[APIKey]:
        """Return every candidate key sharing *prefix* (there may be
        multiple, e.g. after key rotation). The service layer
        ``verify``s each candidate against the provided plaintext."""

    async def update(self, key: APIKey) -> None:
        """Persist changes (e.g. usage stats, revocation)."""

    async def delete(self, key_id: str) -> bool:
        """Hard-delete the key. Returns ``True`` if it existed."""

    async def list_for_user(self, user_id: str) -> List[APIKey]:
        """Return every key owned by a user, sorted by
        ``created_at`` desc."""

    async def list_all(
        self, *, limit: int = 100, offset: int = 0, active_only: bool = False
    ) -> List[APIKey]:
        """Admin: return a paginated slice of every key."""

    async def cleanup_expired(self) -> int:
        """Delete every expired + inactive key. Returns the count."""

    async def load_prefix_index(self, prefix: str) -> List[str]:
        """Return the list of ``key_id``s registered for *prefix*.

        Used by the service layer to do O(1) lookup on validation
        before the per-candidate bcrypt verify.
        """

    async def add_to_prefix_index(self, key: APIKey) -> None:
        """Register *key*'s ``key_id`` under ``key.key_prefix``.

        Idempotent: re-adding an existing ``key_id`` is a no-op.
        """

    async def remove_from_prefix_index(self, prefix: str, key_id: str) -> None:
        """Unregister *key_id* from *prefix*. No-op if absent."""


@runtime_checkable
class APIKeyClaimPolicyRepository(Protocol):
    """Persistence for the per-API-key claim policy.

    API key counterpart of :class:`ClientClaimPolicyRepository`.
    The payload is the same ``rules`` list; the owner key is
    ``api_key_id`` instead of ``client_id``.

    Missing policies are not an error — the
    ``ClaimPolicyService`` falls back to the built-in default
    (the namespaced RBAC roles + permissions claim pair).
    """

    async def get_by_api_key(self, api_key_id: str) -> Optional[APIKeyClaimPolicy]:
        """Return the policy for *api_key_id*, or ``None`` if no
        policy is configured for that key."""

    async def save(self, policy: APIKeyClaimPolicy) -> None:
        """Persist the policy. Overwrites any prior policy for the
        same ``api_key_id`` (the repository owns the
        api_key_id → policy mapping)."""

    async def delete(self, api_key_id: str) -> bool:
        """Remove the policy for *api_key_id*. Returns ``True`` on
        success, ``False`` if no policy was configured."""


@runtime_checkable
class ClientClaimPolicyRepository(Protocol):
    """Persistence for the per-OAuth2-client claim policy.

    A claim policy is a list of declarative rules that decide
    which custom claims (RBAC roles, RBAC permissions, user
    attributes, static values, JWT metadata) are embedded in
    access tokens / ID tokens / UserInfo responses, and where
    the values come from. See
    ``authglow.models.claim_policy.ClientClaimPolicy`` for the
    payload schema and ``authglow.services.claim_policy`` for
    the interpretation.

    The policy is looked up at token-issuance time by
    ``client_id`` (one policy per client, replaced on
    update). Missing policies are not an error — the
    ``ClaimPolicyService`` falls back to the built-in default
    (the namespaced RBAC roles + permissions claim pair).
    """

    async def get_by_client(self, client_id: str) -> Optional[ClientClaimPolicy]:
        """Return the policy for *client_id*, or ``None`` if no
        policy is configured for that client."""

    async def save(self, policy: ClientClaimPolicy) -> None:
        """Persist the policy. Overwrites any prior policy for the
        same ``client_id`` (the repository owns the
        client_id → policy mapping)."""

    async def delete(self, client_id: str) -> bool:
        """Remove the policy for *client_id*. Returns ``True`` on
        success, ``False`` if no policy was configured."""
