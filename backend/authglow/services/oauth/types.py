"""Value objects shared by the token-endpoint grant handlers.

``TokenRequest`` is the parsed form plus the transport-derived values
(client IP, user agent, DPoP proof): the handlers never touch a
Starlette ``Request``. ``TokenContext`` carries the services the
router resolved through its dependency injection, and ``TokenResult``
tells the router what to send back.
"""

from dataclasses import dataclass
from typing import List, Optional

from authglow.core.config import Settings
from authglow.models.token import Token
from authglow.services.audit import AuditService
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.jwt import JWTService
from authglow.services.oauth2 import OAuth2Service
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.user import UserService


@dataclass(frozen=True)
class TokenRequest:
    """The token-endpoint form with the request-derived bits resolved."""

    grant_type: str
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    basic_client_id: Optional[str] = None
    basic_client_secret: Optional[str] = None
    client_assertion_type: Optional[str] = None
    client_assertion: Optional[str] = None
    code: Optional[str] = None
    device_code: Optional[str] = None
    redirect_uri: Optional[str] = None
    refresh_token: Optional[str] = None
    scope: Optional[str] = None
    resource: Optional[List[str]] = None
    code_verifier: Optional[str] = None
    dpop_proof: Optional[str] = None
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None


@dataclass(frozen=True)
class TokenContext:
    """Services available to every grant handler."""

    oauth2_service: OAuth2Service
    jwt_service: JWTService
    refresh_token_service: RefreshTokenService
    audit_service: AuditService
    storage: UserService
    settings: Settings
    claim_policy_service: ClaimPolicyService


@dataclass(frozen=True)
class TokenResult:
    """What a grant handler returns to the router.

    ``set_auth_cookies`` asks the router to write the first-party
    session cookies. The refresh and authorization-code flows set it;
    the machine-to-machine grants never do.
    """

    response: Token
    set_auth_cookies: bool = False


class ClaimsRequestError(Exception):
    """OIDC §5.5 refusal: an essential claim the client asked for is missing.

    Carries the ``error_description`` only. The router renders the
    ``claims_request_invalid`` 400 body, keeping HTTP response building
    out of the service layer.
    """
