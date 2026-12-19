"""User profile and account management API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from authglow.api.dependencies import get_settings_dep
from authglow.api.oauth_helpers import _clear_auth_cookies
from authglow.api.oauth_shared import get_current_user
from authglow.core.config import Settings
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.core.safeword_store import (
    SafewordPurpose,
    consume_challenge,
    issue_challenge,
)
from authglow.models.oauth_client import RotateSecretChallenge
from authglow.models.user import User
from authglow.models.user_profile import (
    ChangeEmailRequest,
    ChangePasswordRequest,
    DeleteAccountRequest,
    UserPreferences,
    UserPreferencesUpdate,
    UserProfileResponse,
    UserProfileUpdate,
)
from authglow.services.auth.token_blacklist import token_blacklist
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.user_profile import UserProfileService

router = APIRouter(prefix="/api/profile", tags=["User Profile"])


class DeactivateConfirm(BaseModel):
    """Safeword confirmation for self-deactivation (see
    ``POST /api/profile/me/deactivate/challenge``)."""

    challenge_id: str
    word: str


@router.get("/me", response_model=UserProfileResponse)
async def get_my_profile(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    """Get current user's profile."""
    profile_service = UserProfileService()
    profile = await profile_service.get_user_profile(current_user.id)

    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")

    profile.scopes = current_user.scopes

    return profile


@router.patch("/me", response_model=UserProfileResponse)
async def update_my_profile(
    profile_update: UserProfileUpdate, current_user: User = Depends(get_current_user)
) -> UserProfileResponse:
    """Update current user's profile."""
    profile_service = UserProfileService()
    profile = await profile_service.update_user_profile(current_user.id, profile_update)

    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")

    return profile


@router.post("/me/change-password", response_model=None)
async def change_my_password(
    password_request: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    """Change current user's password.

    Session revocation (ported from the removed POST /api/password/change):
    all refresh tokens are revoked by the service, the current access token
    JTI is blacklisted, and auth cookies are cleared — the user is signed
    out everywhere, including this browser.
    """
    profile_service = UserProfileService()

    ip_address = request.client.host if request.client else None

    success, message = await profile_service.change_password(
        current_user.id,
        password_request.current_password,
        password_request.new_password,
        ip_address,
    )

    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    access_token = request.cookies.get(settings.auth_cookie_access_name)
    if access_token:
        jwt_service = await get_jwt_service()
        token_data = await jwt_service.decode_token(access_token)
        if token_data and token_data.jti:
            await token_blacklist().revoke(token_data.jti, token_data.exp.timestamp())
    _clear_auth_cookies(response, settings)

    return {"message": "Password changed. Please sign in again with your new password."}


@router.post("/me/change-email", response_model=None)
async def change_my_email(
    email_request: ChangeEmailRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Change current user's email (requires verification)."""
    profile_service = UserProfileService()

    ip_address = request.client.host if request.client else None

    success, message = await profile_service.change_email(
        current_user.id, email_request.new_email, email_request.password, ip_address
    )

    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    return {"message": message}


@router.delete("/me", status_code=status.HTTP_200_OK, response_model=None)
async def delete_my_account(
    delete_request: DeleteAccountRequest,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Delete current user's account (permanent)."""
    profile_service = UserProfileService()

    success, message = await profile_service.delete_account(
        current_user.id, delete_request.password, delete_request.confirmation
    )

    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    return {"message": message}


@router.post("/me/deactivate/challenge", response_model=RotateSecretChallenge)
@limiter.limit("30/hour")
async def request_deactivate_challenge(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> RotateSecretChallenge:
    """Issue a single-use safeword challenge for self-deactivation.

    The destructive ``POST /api/profile/me/deactivate`` call only
    accepts a challenge minted here, bound to the caller's own user id.
    """
    issued = issue_challenge(current_user.id, SafewordPurpose.ACCOUNT_DEACTIVATE)
    return RotateSecretChallenge(
        challenge_id=issued["challenge_id"],
        word=issued["word"],
        expires_at=issued["expires_at"],
    )


@router.post("/me/deactivate", response_model=None)
@limiter.limit("20/hour")
async def deactivate_my_account(
    confirm: DeactivateConfirm,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    """Deactivate current user's account (can be reactivated).

    Requires a valid safeword challenge from
    ``POST /api/profile/me/deactivate/challenge``. On success all of
    the user's refresh tokens are revoked and the auth cookies are
    cleared, so the caller is effectively logged out and must sign in
    again after a reactivation.
    """
    consume_challenge(
        confirm.challenge_id,
        current_user.id,
        confirm.word,
        SafewordPurpose.ACCOUNT_DEACTIVATE,
    )
    profile_service = UserProfileService()

    success, message = await profile_service.deactivate_account(current_user.id)

    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    # Log the user out for real: revoke every refresh token (sessions)
    # and drop the auth cookies, otherwise the just-deactivated account
    # keeps working until the access token expires.
    await RefreshTokenService().revoke_user_tokens(current_user.id)
    _clear_auth_cookies(response, settings)

    return {"message": message}


@router.post("/me/reactivate", response_model=None)
async def reactivate_my_account(current_user: User = Depends(get_current_user)) -> dict:
    """Reactivate current user's account."""
    profile_service = UserProfileService()

    success, message = await profile_service.reactivate_account(current_user.id)

    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    return {"message": message}


@router.get("/me/preferences", response_model=UserPreferences)
async def get_my_preferences(current_user: User = Depends(get_current_user)) -> UserPreferences:
    """Get current user's preferences."""
    profile_service = UserProfileService()
    preferences = await profile_service.get_user_preferences(current_user.id)

    return preferences


@router.patch("/me/preferences", response_model=UserPreferences)
async def update_my_preferences(
    preferences_update: UserPreferencesUpdate,
    current_user: User = Depends(get_current_user),
) -> UserPreferences:
    """Update current user's preferences."""
    profile_service = UserProfileService()
    preferences = await profile_service.update_user_preferences(current_user.id, preferences_update)

    return preferences
