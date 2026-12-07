"""Admin jwk key administration endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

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
    get_admin_jwt_service,
    get_audit_service,
)
from authglow.api.dependencies import get_settings_dep
from authglow.core.config import Settings
from authglow.core.rate_limit import limiter
from authglow.core.safeword_store import (
    SafewordPurpose,
    consume_challenge,
    issue_challenge,
)
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.jwt import JWTService

router = APIRouter(prefix="/api/admin")


class JwkRotateChallenge(BaseModel):
    challenge_id: str
    word: str
    expires_at: str


class JwkRotateConfirm(BaseModel):
    challenge_id: str
    word: str


@router.get("/jwk-keys", response_model=None)
async def get_jwk_keys(
    current_user: User = require_user_with_permission(["keys.manage", "admin.read"]),
    settings: Settings = Depends(get_settings_dep),
    jwt_service: JWTService = Depends(get_admin_jwt_service),
) -> dict:
    """Get all JWK keys in the keyring."""
    info = jwt_service.get_keyring_info()

    keys_list = []
    # Refactor (repository pattern): route the keyring read
    # through ``KeyStoreRepository.read_public_key`` instead of
    # ``os.path`` + ``open()`` so a future Postgres impl does
    # not have to mimic the file-system PEM layout.
    from authglow.repositories.dependencies import (
        get_keystore_repository,
    )

    keystore = get_keystore_repository(settings=settings)
    for kid, meta in info["keys"].items():
        pub_pem = await keystore.read_public_key(kid)
        has_file = pub_pem is not None
        try:
            if pub_pem is not None:
                from cryptography.hazmat.backends import default_backend
                from cryptography.hazmat.primitives import serialization

                pub_key = serialization.load_pem_public_key(pub_pem, backend=default_backend())
                key_size = getattr(pub_key, "key_size", None)
            else:
                key_size = meta.get("key_size", None)
        except Exception:
            key_size = meta.get("key_size", None)

        keys_list.append(
            {
                "kid": kid,
                "status": meta.get("status"),
                "created_at": meta.get("created_at"),
                "retired_at": meta.get("retired_at"),
                "revoked_at": meta.get("revoked_at"),
                "algorithm": meta.get("algorithm"),
                "key_size": key_size,
                "file_exists": has_file,
                "is_active": kid == info["active_kid"],
            }
        )

    keys_list.sort(key=lambda k: k.get("created_at", ""), reverse=True)
    return {"active_kid": info["active_kid"], "keys": keys_list}


@router.post("/jwk-keys/rotate/challenge", response_model=JwkRotateChallenge)
@limiter.limit("120/hour")
async def request_rotate_jwk_keys_challenge(
    request: Request,
    current_user: User = require_user_with_permission("keys.manage"),
) -> JwkRotateChallenge:
    """Issue a single-use safeword challenge for the destructive
    ``POST /api/admin/jwk-keys/rotate`` call.

    Rotating the active signing key invalidates every access and
    ID token signed with the previous key (after the verifying
    window expires), so the operator must type a server-issued
    safeword before the call is accepted.
    """
    # We bind the challenge to the literal "global" target id â€”
    # there is only one active keyring at a time, and scoping the
    # challenge to a per-kid value would be misleading.
    issued = issue_challenge("global", SafewordPurpose.JWK_ROTATE)
    return JwkRotateChallenge(
        challenge_id=issued["challenge_id"],
        word=issued["word"],
        expires_at=issued["expires_at"].isoformat(),
    )


@router.post("/jwk-keys/rotate", response_model=None)
@limiter.limit("20/minute")
async def rotate_jwk_keys(
    request: Request,
    body: JwkRotateConfirm,
    current_user: User = require_user_with_permission("keys.manage"),
    audit_service: AuditService = Depends(get_audit_service),
    jwt_service: JWTService = Depends(get_admin_jwt_service),
) -> dict:
    """Rotate the active JWK signing key.

    Requires a valid safeword challenge from
    ``/api/admin/jwk-keys/rotate/challenge``.
    """
    consume_challenge(body.challenge_id, "global", body.word, SafewordPurpose.JWK_ROTATE)

    result = await jwt_service.rotate_keys()

    await audit_service.log_event(
        event_type="jwk_key_rotated",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"old_kid": result["old_kid"], "new_kid": result["new_kid"]},
        severity="warning",
    )

    return {
        "message": "JWK key rotated successfully",
        "old_kid": result["old_kid"],
        "new_kid": result["new_kid"],
    }


@router.post("/jwk-keys/{kid}/revoke", response_model=None)
@limiter.limit("20/minute")
async def revoke_jwk_key(
    kid: str,
    request: Request,
    current_user: User = require_user_with_permission("keys.manage"),
    audit_service: AuditService = Depends(get_audit_service),
    jwt_service: JWTService = Depends(get_admin_jwt_service),
) -> dict:
    """Revoke a JWK key. Active key cannot be revoked."""
    # ``revoke_key`` is async â€” an un-awaited call here silently no-op'd
    # (coroutine never run, truthy result masked the 400 branch).
    success = await jwt_service.revoke_key(kid)

    if not success:
        raise HTTPException(
            status_code=400,
            detail="Cannot revoke key: either it is the active key or it does not exist",
        )

    await audit_service.log_event(
        event_type="jwk_key_revoked",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"kid": kid},
        severity="warning",
    )

    return {"message": f"JWK key {kid} revoked successfully"}
