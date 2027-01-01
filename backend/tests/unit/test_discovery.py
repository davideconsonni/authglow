"""OIDC Discovery conformance tests — Workstream E.

Validates the conformance remediation plan's claim that
``/.well-known/openid-configuration`` only advertises response
types and grant types that the Authorization Server actually
implements, and that the Dynamic Client Registration endpoint
refuses the deprecated ``implicit`` grant.

Context: implicit grant removal, OAuth 2.0 Security BCP §2.1.2.
"""

from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import get_oauth2_client_storage
from authglow.api.oauth_shared import get_audit_service


def _build_test_app(oidc_router) -> FastAPI:
    """Build a minimal FastAPI app hosting only the OIDC router.

    A fresh app per call keeps tests isolated from each other
    (no shared ``dependency_overrides`` between cases).
    """
    app = FastAPI()
    app.include_router(oidc_router)
    return app


# ---------------------------------------------------------------------------
# Discovery document — only announce what is implemented
# ---------------------------------------------------------------------------


class TestOpenIDConfigurationDiscovery:
    """Conformance: discovery metadata must not advertise unsupported flows.

    AuthGlow implements the ``authorization_code`` flow with PKCE.
    The implicit grant is forbidden by the OAuth 2.0 Security BCP
    and has never been wired to any handler in this codebase.
    """

    def test_discovery_no_implicit_grant(self, test_settings):
        from authglow.api.oidc import router

        app = _build_test_app(router)
        client = TestClient(app)

        response = client.get("/.well-known/openid-configuration")

        assert response.status_code == 200, response.text
        body = response.json()
        assert "implicit" not in body["grant_types_supported"], (
            "Discovery must not advertise the deprecated 'implicit' grant "
            "(OAuth 2.0 Security BCP §2.1.2)."
        )

    def test_discovery_response_types_code_only(self, test_settings):
        from authglow.api.oidc import router

        app = _build_test_app(router)
        client = TestClient(app)

        response = client.get("/.well-known/openid-configuration")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["response_types_supported"] == ["code"], (
            f"Only 'code' is implemented, got: {body['response_types_supported']}"
        )

    def test_discovery_code_challenge_s256_only(self, test_settings):
        from authglow.api.oidc import router

        app = _build_test_app(router)
        client = TestClient(app)

        response = client.get("/.well-known/openid-configuration")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["code_challenge_methods_supported"] == ["S256"], (
            "PKCE S256 is the only supported code_challenge_method."
        )

    def test_discovery_required_endpoints_present(self, test_settings):
        from authglow.api.oidc import router

        app = _build_test_app(router)
        client = TestClient(app)

        response = client.get("/.well-known/openid-configuration")

        assert response.status_code == 200, response.text
        body = response.json()

        # Authorization Server core endpoints per OIDC Core §3 / OAuth 2.0 §3.
        assert body["issuer"], "issuer must be set"
        assert body["authorization_endpoint"].endswith("/oauth2/authorize")
        assert body["token_endpoint"].endswith("/oauth2/token")
        assert body["userinfo_endpoint"].endswith("/oauth2/userinfo")
        assert body["jwks_uri"].endswith("/.well-known/jwks.json")
        # Optional but always advertised by AuthGlow:
        assert body["registration_endpoint"].endswith("/oauth2/register")
        assert body["revocation_endpoint"].endswith("/oauth2/revoke")
        assert body["introspection_endpoint"].endswith("/oauth2/introspect")
        assert body["end_session_endpoint"].endswith("/oauth2/logout")


class TestDiscoveryMetadataHonesty:
    """A8: the document advertises exactly what is implemented and
    includes the RECOMMENDED parameter-support declarations."""

    def _get(self, test_settings):
        from authglow.api.oidc import router

        app = _build_test_app(router)
        client = TestClient(app)
        response = client.get("/.well-known/openid-configuration")
        assert response.status_code == 200, response.text
        return response.json()

    def test_form_post_not_advertised(self, test_settings):
        """``form_post`` was advertised for years without any handler."""
        body = self._get(test_settings)
        assert "form_post" not in body["response_modes_supported"]

    def test_fragment_not_advertised(self, test_settings):
        """OA-202: only ``query`` is emitted — snapshot guard.

        Fails if anyone re-adds ``fragment`` (or any other mode)
        without implementing it. Re-adding a mode requires updating
        this test consciously, together with the emitter.
        """
        body = self._get(test_settings)
        assert body["response_modes_supported"] == ["query"]

    def test_parameter_support_flags(self, test_settings):
        body = self._get(test_settings)
        # The ``claims`` request parameter IS implemented (§5.5).
        assert body["claims_parameter_supported"] is True
        # Request objects are NOT supported — declared honestly.
        assert body["request_parameter_supported"] is False
        assert body["request_uri_parameter_supported"] is False
        assert body["require_request_uri_registration"] is False

    def test_frontchannel_logout_session_supported(self, test_settings):
        """Front-channel logout fires with iss/sid → declare the pair."""
        body = self._get(test_settings)
        assert body["frontchannel_logout_supported"] is True
        assert body["frontchannel_logout_session_supported"] is True

    def test_client_auth_signing_algorithms_advertised(self, test_settings):
        body = self._get(test_settings)
        algs = body["token_endpoint_auth_signing_alg_values_supported"]
        assert "HS256" in algs and "RS256" in algs

    def test_unset_optional_documentation_fields_are_omitted(self, test_settings):
        """Omit optional metadata instead of emitting JSON null (strict clients)."""
        body = self._get(test_settings)
        for field in (
            "service_documentation",
            "op_policy_uri",
            "op_tos_uri",
        ):
            assert field not in body

    def test_discovery_key_set_snapshot(self, test_settings):
        """OA-403: the document has exactly these top-level keys.

        Adding or removing a field (even an honest one) must update
        this list consciously — silent discovery drift breaks RPs.
        OA-501 added ``pushed_authorization_request_endpoint`` (RFC 9126).
        """
        body = self._get(test_settings)
        assert set(body.keys()) == {
            "issuer",
            "authorization_endpoint",
            "token_endpoint",
            "userinfo_endpoint",
            "jwks_uri",
            "registration_endpoint",
            "scopes_supported",
            "response_types_supported",
            "response_modes_supported",
            "grant_types_supported",
            "subject_types_supported",
            "id_token_signing_alg_values_supported",
            "token_endpoint_auth_methods_supported",
            "claims_supported",
            "code_challenge_methods_supported",
            "dpop_signing_alg_values_supported",
            "authorization_response_iss_parameter_supported",
            "client_id_metadata_document_supported",
            "device_authorization_endpoint",
            "revocation_endpoint",
            "introspection_endpoint",
            "end_session_endpoint",
            "pushed_authorization_request_endpoint",
            "frontchannel_logout_supported",
            "frontchannel_logout_session_supported",
            "backchannel_logout_supported",
            "claims_parameter_supported",
            "request_parameter_supported",
            "request_uri_parameter_supported",
            "require_request_uri_registration",
            "token_endpoint_auth_signing_alg_values_supported",
        }


class TestPublishableKids:
    """OA-403: revoked (and unknown-status) kids never reach the public JWKS."""

    def test_only_active_and_verifying(self, test_settings):
        from authglow.api.oidc import _publishable_kids

        keyring = {
            "keys": {
                "k-active": {"status": "active"},
                "k-verifying": {"status": "verifying"},
                "k-revoked": {"status": "revoked"},
                "k-legacy": {},
            }
        }
        assert sorted(_publishable_kids(keyring)) == ["k-active", "k-verifying"]

    def test_empty_keyring(self, test_settings):
        from authglow.api.oidc import _publishable_kids

        assert _publishable_kids({}) == []
        assert _publishable_kids({"keys": {}}) == []


# ---------------------------------------------------------------------------
# Dynamic Client Registration — reject the implicit grant
# ---------------------------------------------------------------------------


class TestDynamicClientRegistrationRejectsImplicit:
    """Conformance: DCR must refuse registration requests that include the
    deprecated ``implicit`` grant type, both at the Pydantic model level
    (clear message) and at the DCR endpoint (HTTP 400).
    """

    def _build_mock_storage(self) -> MagicMock:
        storage = MagicMock()
        storage.generate_client_secret.return_value = "fake-plaintext-secret"
        storage.create_client = AsyncMock()
        return storage

    def _build_mock_audit(self) -> MagicMock:
        audit = MagicMock()
        audit.log_event = AsyncMock()
        return audit

    def test_dcr_rejects_implicit_grant(self, test_settings):
        from authglow.api.oidc import router

        storage = self._build_mock_storage()
        audit = self._build_mock_audit()

        app = _build_test_app(router)
        client = TestClient(app)

        app.dependency_overrides[get_oauth2_client_storage] = lambda: storage
        app.dependency_overrides[get_audit_service] = lambda: audit
        response = client.post(
            "/oauth2/register",
            json={
                "redirect_uris": ["https://example.com/callback"],
                "client_name": "Legacy Implicit Client",
                "grant_types": ["implicit"],
                "token_endpoint_auth_method": "none",
            },
        )

        assert response.status_code == 400, response.text
        detail = response.json().get("detail", "")
        assert "implicit" in str(detail).lower() or "grant" in str(detail).lower(), (
            f"Expected rejection message referencing 'implicit' or 'grant', got: {detail!r}"
        )
        # Storage must NOT have been called — the validator rejects before persistence.
        storage.create_client.assert_not_called()

    def test_dcr_accepts_public_authorization_code_only(self, test_settings):
        from authglow.api.oidc import router

        storage = self._build_mock_storage()
        audit = self._build_mock_audit()

        app = _build_test_app(router)
        client = TestClient(app)

        app.dependency_overrides[get_oauth2_client_storage] = lambda: storage
        app.dependency_overrides[get_audit_service] = lambda: audit
        response = client.post(
            "/oauth2/register",
            json={
                "redirect_uris": ["https://example.com/callback"],
                "client_name": "Modern AuthCode Client",
                "grant_types": ["authorization_code"],
            },
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["grant_types"] == ["authorization_code"]
        assert body["client_id"]
        assert body["token_endpoint_auth_method"] == "none"
        assert "client_secret" not in body
        # The mock storage must have received exactly one create call.
        storage.create_client.assert_awaited_once()
