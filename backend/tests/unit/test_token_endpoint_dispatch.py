"""The token-endpoint dispatcher turns handler outcomes into responses.

``handle_authorization_code`` can refuse an OIDC §5.5 essential claim
without raising an ``OAuth2Error``: it raises ``ClaimsRequestError``
and the router renders the ``claims_request_invalid`` 400 body. Before
CLEAN-08 that response was returned directly from inside the branch;
this test pins the new boundary.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.responses import JSONResponse

from authglow.services.oauth.types import ClaimsRequestError


async def test_authorization_code_claims_error_becomes_json_response(http_request):
    from authglow.api.oauth_token import token_endpoint

    with patch.dict(
        "authglow.api.oauth_token._GRANT_HANDLERS",
        {
            "authorization_code": AsyncMock(
                side_effect=ClaimsRequestError("Essential claim missing: acr")
            )
        },
    ):
        out = await token_endpoint(
            request=http_request,
            response=MagicMock(),
            grant_type="authorization_code",
            storage=AsyncMock(),
            jwt_service=MagicMock(),
            oauth2_service=MagicMock(),
            refresh_token_service=AsyncMock(),
            audit_service=AsyncMock(),
        )

    assert isinstance(out, JSONResponse)
    assert out.status_code == 400
    assert json.loads(out.body) == {
        "error": "claims_request_invalid",
        "error_description": "Essential claim missing: acr",
    }
