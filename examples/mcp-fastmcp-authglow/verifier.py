"""JOSE ``typ`` and ``cnf`` enforcing wrapper around FastMCP's JWTVerifier.

FastMCP 4.2.12's ``JWTVerifier`` validates signature, issuer, audience,
expiry and scopes, but it does not enforce the JOSE header ``typ`` (verified
against the installed 4.2.12 source). AuthGlow resource-bound access tokens
MUST carry ``typ=at+jwt`` and Resource Servers MUST accept only ``at+jwt`` or
``application/at+jwt`` (case-insensitive), rejecting missing/other ``typ``
(including an ID token's validly-signed ``typ=JWT``) and rejecting tokens
carrying a DPoP ``cnf`` claim because bound flows are Bearer-only in v1.
"""

from __future__ import annotations

from typing import Optional

import jwt
from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.server.auth.providers.jwt import JWTVerifier

ACCEPTED_TYP = {"at+jwt", "application/at+jwt"}


class TypEnforcingJWTVerifier(TokenVerifier):
    """TokenVerifier that rejects missing/wrong ``typ`` and ``cnf`` tokens."""

    def __init__(self, inner: JWTVerifier) -> None:
        # Propagate the inner verifier's base settings so FastMCP can inspect
        # this verifier like any other TokenVerifier.
        super().__init__(
            base_url=getattr(inner, "base_url", None),
            required_scopes=getattr(inner, "required_scopes", None),
        )
        self._inner = inner

    async def verify_token(self, token: str) -> Optional[AccessToken]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            return None

        typ = header.get("typ")
        if not isinstance(typ, str) or typ.lower() not in ACCEPTED_TYP:
            return None

        access = await self._inner.verify_token(token)
        if access is None:
            return None

        claims = getattr(access, "claims", None) or {}
        if "cnf" in claims:
            return None

        return access
