"""OpenID Connect service."""

from datetime import datetime
from typing import List, Optional

from authglow.core.json_types import JsonDict
from authglow.models.oidc import SCOPE_TO_CLAIMS, UserInfoResponse
from authglow.models.user import User
from authglow.services.oidc_claims import ClaimsEssentialMissingError, apply_claims_request
from authglow.services.user import UserService as UserStorage


class OIDCService:
    """Service for OpenID Connect operations."""

    def __init__(self) -> None:
        """Initialize OIDC service."""
        self.user_storage = UserStorage()

    @staticmethod
    def _standard_claims(user: User) -> JsonDict:
        """Every OIDC Core §5.1 standard claim the user has data for.

        The dict is the single source of truth: ``get_user_info`` filters it
        by scopes (and the ``claims`` request parameter), ``build_user_claims``
        by scopes, and the ID token builder uses it when a client explicitly
        requests an ``id_token`` claim via the ``claims`` parameter.
        """
        claims: JsonDict = {}

        def _text(attr: str) -> Optional[str]:
            value = getattr(user, attr, None)
            return value if isinstance(value, str) and value else None

        first_name = _text("first_name")
        last_name = _text("last_name")
        middle_name = _text("middle_name")
        if first_name or last_name or middle_name:
            name_parts = [p for p in (first_name, middle_name, last_name) if p]
            if name_parts:
                claims["name"] = " ".join(name_parts)
            if first_name:
                claims["given_name"] = first_name
            if last_name:
                claims["family_name"] = last_name
            if middle_name:
                claims["middle_name"] = middle_name

        nickname = _text("nickname")
        if nickname:
            claims["nickname"] = nickname
        email = _text("email")
        if email:
            claims["preferred_username"] = email
        profile_url = _text("profile_url")
        if profile_url:
            claims["profile"] = profile_url
        avatar_url = _text("avatar_url")
        if avatar_url:
            claims["picture"] = avatar_url
        website = _text("website")
        if website:
            claims["website"] = website
        gender = _text("gender")
        if gender:
            claims["gender"] = gender
        birthdate = _text("birthdate")
        if birthdate:
            claims["birthdate"] = birthdate
        zoneinfo = _text("zoneinfo") or _text("timezone")
        if zoneinfo:
            claims["zoneinfo"] = zoneinfo
        locale = _text("locale") or _text("language")
        if locale:
            claims["locale"] = locale
        updated_at = getattr(user, "updated_at", None)
        if isinstance(updated_at, datetime):
            claims["updated_at"] = int(updated_at.timestamp())

        if email:
            claims["email"] = email
            claims["email_verified"] = getattr(user, "email_verified", False) is True

        phone = _text("phone")
        if phone:
            claims["phone_number"] = phone
            claims["phone_number_verified"] = getattr(user, "phone_verified", False) is True

        address = getattr(user, "address", None)
        if isinstance(address, dict) and address:
            claims["address"] = address

        return claims

    async def get_user_info(
        self,
        user_id: str,
        scopes: List[str],
        requested_claims: Optional[JsonDict] = None,
    ) -> Optional[UserInfoResponse]:
        """Get user info based on requested scopes and the ``claims`` parameter.

        Args:
            user_id: User identifier
            scopes: List of requested scopes (openid, profile, email, phone, address)
            requested_claims: Parsed OIDC Core §5.5 ``claims`` request, when
                sent on the authorization request. Its ``userinfo`` section
                may request individual claims beyond the granted scopes.

        Returns:
            UserInfoResponse with claims based on scopes/claims request.

        Raises:
            ClaimsEssentialMissingError: when an ``essential`` userinfo claim
                is not available.
        """
        user = await self.user_storage.get_user(user_id)
        if not user:
            return None

        available = self._standard_claims(user)
        scope_claims = self.filter_claims_by_scopes(
            {**available, "sub": user_id}, scopes
        )
        scope_claims.pop("sub", None)

        if requested_claims:
            sub_request = requested_claims.get("userinfo") or {}
            if sub_request:
                filtered, missing = apply_claims_request(
                    "userinfo",
                    requested_claims,
                    {**available, "sub": user_id},
                )
                if missing:
                    raise ClaimsEssentialMissingError(
                        "Essential claims requested by the client are not available: "
                        + ", ".join(sorted(missing))
                    )
                filtered.pop("sub", None)
                scope_claims = {**scope_claims, **filtered}

        return UserInfoResponse(sub=user_id, **scope_claims)

    def build_all_standard_claims(self, user: User) -> JsonDict:
        """Return every available OIDC standard claim for *user* (no sub)."""
        return self._standard_claims(user)

    def build_user_claims(self, user: User, scopes: List[str]) -> JsonDict:
        """Build user claims dict based on scopes.

        Args:
            user: User object
            scopes: List of requested scopes

        Returns:
            Dictionary of user claims
        """
        return self.filter_claims_by_scopes(self._standard_claims(user), scopes)

    def filter_claims_by_scopes(self, claims: JsonDict, scopes: List[str]) -> JsonDict:
        """Filter claims based on requested scopes.

        Args:
            claims: All available claims
            scopes: Requested scopes

        Returns:
            Filtered claims dict
        """
        filtered = {}

        for scope in scopes:
            if scope in SCOPE_TO_CLAIMS:
                for claim in SCOPE_TO_CLAIMS[scope]:
                    if claim in claims:
                        filtered[claim] = claims[claim]

        return filtered
