"""API Key management endpoints."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from authglow.api.admin import user_has_any_permission, user_has_permission
from authglow.api.dependencies import UserStorage
from authglow.api.oauth_shared import get_api_key_service, get_audit_service, get_current_user
from authglow.core.rate_limit import limiter
from authglow.core.safeword_store import (
    SafewordPurpose,
    consume_challenge,
    issue_challenge,
)
from authglow.models.api_key import (
    APIKeyCreate,
    APIKeyCreateResponse,
    APIKeyResponse,
    APIKeyUpdate,
    APIKeyWithSecret,
)
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    APIKeyCreatedMetadata,
    APIKeyRevokedMetadata,
)
from authglow.models.user import User
from authglow.services.api_key import APIKeyService
from authglow.services.audit import AuditService

router = APIRouter(tags=["API Keys"])


class RotateSecretChallenge(BaseModel):
    challenge_id: str
    word: str
    expires_at: str


class SafewordConfirm(BaseModel):
    challenge_id: str
    word: str


@router.post("/api/keys", response_model=APIKeyCreateResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("60/hour")  # Limit API key creation
async def create_api_key(
    request: Request,
    key_data: APIKeyCreate,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> APIKeyCreateResponse:
    """Create a new API key.

    Admins may pass ``user_email`` to create a key for another user.
    Without ``user_email`` the key is created for the authenticated caller.

    The API key secret will only be shown once, so save it securely!
    """
    if key_data.user_email:
        if not await user_has_permission(current_user.id, "users.manage"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Requires the users.manage permission to create API keys for other users",
            )
        user_storage = UserStorage()
        target_user = await user_storage.get_user_by_email(key_data.user_email)
        if not target_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User not found: {key_data.user_email}",
            )
        owner_id = target_user.id
    else:
        owner_id = current_user.id

    # Create the key
    api_key, plaintext_key = await api_key_service.create_key(
        user_id=owner_id,
        key_data=key_data,
        created_by=current_user.id,
        caller_scopes=current_user.scopes,
        is_admin=await user_has_permission(current_user.id, "keys.manage"),
    )

    # Log the creation
    await audit_service.log_event(
        event_type=AuditEventType.API_KEY_CREATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=APIKeyCreatedMetadata(
            key_id=api_key.key_id,
            key_name=api_key.name,
            scopes=api_key.scopes,
            created_by=current_user.id,
            expires_at=api_key.expires_at if hasattr(api_key, "expires_at") else None,
        ),
        ip_address=request.client.host if request.client else None,
    )

    # Return response with plaintext key + scope-filter transparency
    requested_scopes = list(key_data.scopes or [])
    granted_scopes = list(api_key.scopes)
    filtered_scopes = sorted(set(requested_scopes) - set(granted_scopes))
    return APIKeyCreateResponse(
        **api_key.model_dump(),
        api_key=plaintext_key,
        requested_scopes=requested_scopes,
        granted_scopes=granted_scopes,
        filtered_scopes=filtered_scopes,
    )


@router.get("/api/keys", response_model=List[APIKeyResponse])
async def list_my_api_keys(
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> List[APIKeyResponse]:
    """List all API keys for the current user."""
    keys = await api_key_service.get_user_keys(current_user.id)
    return [APIKeyResponse(**key.model_dump()) for key in keys]


@router.get("/api/keys/{key_id}", response_model=APIKeyResponse)
async def get_api_key(
    key_id: str,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> APIKeyResponse:
    """Get details of a specific API key."""
    api_key = await api_key_service.get_key(key_id)

    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")

    # Check ownership
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to view this key")

    # Enrich with user email
    user_storage = UserStorage()
    key_data = api_key.model_dump()
    user = await user_storage.get_user(api_key.user_id)
    key_data["user_email"] = user.email if user else None

    return APIKeyResponse(**key_data)


@router.patch("/api/keys/{key_id}", response_model=APIKeyResponse)
@limiter.limit("120/hour")
async def update_api_key(
    request: Request,
    key_id: str,
    update_data: APIKeyUpdate,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> APIKeyResponse:
    """Update an API key."""
    api_key = await api_key_service.get_key(key_id)

    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")

    # Check ownership
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to update this key")

    # Update
    updates = update_data.model_dump(exclude_none=True)
    updated_key = await api_key_service.update_key(
        key_id,
        updates,
        caller_scopes=current_user.scopes,
        is_admin=await user_has_permission(current_user.id, "keys.manage"),
    )
    if not updated_key:
        raise HTTPException(status_code=404, detail="API key not found after update")

    # Log the update
    await audit_service.log_event(
        event_type="api_key_updated",
        user_id=current_user.id,
        email=current_user.email,
        metadata={
            "key_id": key_id,
            "key_name": api_key.name,
            "updates": list(updates.keys()),
        },
        ip_address=request.client.host if request.client else None,
    )

    return APIKeyResponse(**updated_key.model_dump())


@router.post("/api/keys/{key_id}/revoke", response_model=dict)
@limiter.limit("60/hour")
async def revoke_api_key(
    request: Request,
    key_id: str,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Revoke an API key (makes it inactive but keeps it in the system)."""
    api_key = await api_key_service.get_key(key_id)

    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")

    # Check ownership
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to revoke this key")

    # Revoke
    success = await api_key_service.revoke_key(key_id, current_user.id)

    if not success:
        raise HTTPException(status_code=500, detail="Failed to revoke key")

    # Log the revocation
    await audit_service.log_event(
        event_type=AuditEventType.API_KEY_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=APIKeyRevokedMetadata(
            key_id=key_id,
            key_name=api_key.name,
            scopes=api_key.scopes,
            revoked_by=current_user.id,
            revocation_reason="Revoked by user/admin",
        ),
        severity="warning",
        ip_address=request.client.host if request.client else None,
    )

    return {"message": "API key revoked successfully"}


@router.post("/api/keys/{key_id}/delete/challenge", response_model=RotateSecretChallenge)
@limiter.limit("120/hour")
async def request_delete_api_key_challenge(
    request: Request,
    key_id: str,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> RotateSecretChallenge:
    """Issue a single-use safeword challenge for the destructive
    ``DELETE /api/keys/{key_id}`` call."""
    api_key = await api_key_service.get_key(key_id)
    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to delete this key")

    issued = issue_challenge(key_id, SafewordPurpose.API_KEY_DELETE)
    return RotateSecretChallenge(
        challenge_id=issued["challenge_id"],
        word=issued["word"],
        expires_at=issued["expires_at"].isoformat(),
    )


@router.delete("/api/keys/{key_id}", response_model=None)
@limiter.limit("60/hour")
async def delete_api_key(
    request: Request,
    key_id: str,
    body: SafewordConfirm,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Permanently delete an API key. Requires a valid safeword
    challenge from ``/api/keys/{key_id}/delete/challenge``."""
    consume_challenge(body.challenge_id, key_id, body.word, SafewordPurpose.API_KEY_DELETE)

    api_key = await api_key_service.get_key(key_id)

    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")

    # Check ownership
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to delete this key")

    # Delete
    success = await api_key_service.delete_key(key_id)

    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete key")

    # Log the deletion
    await audit_service.log_event(
        event_type=AuditEventType.API_KEY_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=APIKeyRevokedMetadata(
            key_id=key_id,
            key_name=api_key.name,
            scopes=api_key.scopes,
            revoked_by=current_user.id,
            revocation_reason="Deleted by user/admin",
        ),
        severity="warning",
        ip_address=request.client.host if request.client else None,
    )

    return {"message": "API key deleted successfully"}


@router.post("/api/keys/{key_id}/rotate/challenge", response_model=RotateSecretChallenge)
@limiter.limit("120/hour")
async def request_rotate_api_key_challenge(
    request: Request,
    key_id: str,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> RotateSecretChallenge:
    """Issue a single-use safeword challenge for the destructive
    ``POST /api/keys/{key_id}/rotate`` call.

    Rotating a key invalidates the current plaintext secret and
    gives the operator a fresh one — any cached credential
    immediately stops working. The safeword handshake protects
    against accidental clicks.
    """
    api_key = await api_key_service.get_key(key_id)
    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to rotate this key")

    issued = issue_challenge(key_id, SafewordPurpose.API_KEY_ROTATE)
    return RotateSecretChallenge(
        challenge_id=issued["challenge_id"],
        word=issued["word"],
        expires_at=issued["expires_at"].isoformat(),
    )


@router.post("/api/keys/{key_id}/rotate", response_model=APIKeyWithSecret)
@limiter.limit("60/hour")
async def rotate_api_key(
    request: Request,
    key_id: str,
    body: SafewordConfirm,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> APIKeyWithSecret:
    """Regenerate the plaintext secret for an existing API key.

    Requires a valid safeword challenge from
    ``/api/keys/{key_id}/rotate/challenge``. Returns the rotated
    key with its new ``api_key`` (plaintext) shown **once**.
    """
    consume_challenge(body.challenge_id, key_id, body.word, SafewordPurpose.API_KEY_ROTATE)

    api_key = await api_key_service.get_key(key_id)
    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")
    if api_key.user_id != current_user.id and (
        not await user_has_permission(current_user.id, "keys.manage")
    ):
        raise HTTPException(status_code=403, detail="Not authorized to rotate this key")

    rotated = await api_key_service.rotate_key(key_id)
    if rotated is None:
        raise HTTPException(status_code=500, detail="Failed to rotate key")

    new_api_key, plaintext = rotated

    await audit_service.log_event(
        event_type=AuditEventType.API_KEY_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=APIKeyRevokedMetadata(
            key_id=key_id,
            key_name=new_api_key.name,
            scopes=new_api_key.scopes,
            revoked_by=current_user.id,
            revocation_reason="Rotated by user/admin",
        ),
        severity="warning",
        ip_address=request.client.host if request.client else None,
    )

    response = APIKeyWithSecret(
        **new_api_key.model_dump(),
        api_key=plaintext,
    )
    return response


# Admin endpoints


@router.get("/api/admin/keys", response_model=List[APIKeyResponse])
async def list_all_api_keys(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    active_only: bool = Query(False),
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> List[APIKeyResponse]:
    """List all API keys (requires keys.manage or view-only admin.read)."""
    if not await user_has_any_permission(current_user.id, ["keys.manage", "admin.read"]):
        raise HTTPException(status_code=403, detail="Admin access required")

    keys = await api_key_service.list_all_keys(limit=limit, offset=offset, active_only=active_only)

    # Enrich with user email
    user_storage = UserStorage()
    responses = []
    for key in keys:
        key_data = key.model_dump()
        user = await user_storage.get_user(key.user_id)
        key_data["user_email"] = user.email if user else None
        responses.append(APIKeyResponse(**key_data))

    return responses


@router.get("/api/admin/keys/{key_id}", response_model=APIKeyResponse)
async def get_single_api_key(
    key_id: str,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> APIKeyResponse:
    """Get a single API key by ID (requires keys.manage or view-only admin.read)."""
    if not await user_has_any_permission(current_user.id, ["keys.manage", "admin.read"]):
        raise HTTPException(status_code=403, detail="Admin access required")

    api_key = await api_key_service.get_key(key_id)
    if api_key is None:
        raise HTTPException(status_code=404, detail="API key not found")

    key_data = api_key.model_dump()
    user_storage = UserStorage()
    user = await user_storage.get_user(api_key.user_id)
    key_data["user_email"] = user.email if user else None
    return APIKeyResponse(**key_data)


@router.get("/api/admin/users/{user_id}/keys", response_model=List[APIKeyResponse])
async def list_user_api_keys(
    user_id: str,
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
) -> List[APIKeyResponse]:
    """List all API keys for a specific user (requires keys.manage or view-only admin.read)."""
    if not await user_has_any_permission(current_user.id, ["keys.manage", "admin.read"]):
        raise HTTPException(status_code=403, detail="Admin access required")

    keys = await api_key_service.get_user_keys(user_id)
    return [APIKeyResponse(**key.model_dump()) for key in keys]


@router.post("/api/admin/keys/cleanup", response_model=None)
async def cleanup_expired_keys(
    current_user: User = Depends(get_current_user),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Delete all expired and inactive API keys (requires keys.manage)."""
    if not await user_has_permission(current_user.id, "keys.manage"):
        raise HTTPException(status_code=403, detail="Admin access required")

    deleted_count = await api_key_service.cleanup_expired_keys()

    # Log cleanup
    await audit_service.log_event(
        event_type=AuditEventType.API_KEY_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=APIKeyRevokedMetadata(
            key_id="multiple",
            key_name="expired_keys_cleanup",
            scopes=[],
            revoked_by=current_user.id,
            revocation_reason=f"Cleanup: {deleted_count} expired keys removed",
        ),
    )

    return {"message": f"Cleaned up {deleted_count} expired API keys"}
