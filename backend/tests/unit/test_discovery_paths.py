"""Path-aware OIDC Discovery and RFC 8414 metadata tests (spec §3.1/§13.10)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.middleware.issuer_prefix import IssuerPrefixMiddleware


def _build_app(router, *, root_path: str = "", with_prefix_middleware=None) -> FastAPI:
    app = FastAPI(root_path=root_path)
    if with_prefix_middleware is not None:
        app.add_middleware(IssuerPrefixMiddleware, settings=with_prefix_middleware)
    app.include_router(router)
    return app


def _expect_path(issuer: str) -> tuple[str, str]:
    from urllib.parse import urlparse

    path = urlparse(issuer).path.rstrip("/")
    return f"{path}/.well-known/openid-configuration", (
        f"/.well-known/oauth-authorization-server{path}"
    )


class TestDiscoveryMetadataParity:
    """OIDC Discovery and RFC 8414 serve identical metadata (no-path issuer)."""

    def test_both_documents_are_identical_and_have_core_capabilities(self, test_settings):
        from authglow.api.oidc import router

        client = TestClient(_build_app(router))
        oidc = client.get("/.well-known/openid-configuration")
        rfc = client.get("/.well-known/oauth-authorization-server")

        assert oidc.status_code == 200, oidc.text
        assert rfc.status_code == 200, rfc.text
        oidc_body = oidc.json()
        rfc_body = rfc.json()
        assert oidc_body == rfc_body

        assert oidc_body["issuer"] == test_settings.issuer
        assert oidc_body["jwks_uri"] == f"{test_settings.issuer}/.well-known/jwks.json"
        expected_endpoints = {
            "authorization_endpoint": "/oauth2/authorize",
            "token_endpoint": "/oauth2/token",
            "userinfo_endpoint": "/oauth2/userinfo",
            "registration_endpoint": "/oauth2/register",
            "device_authorization_endpoint": "/oauth2/device/authorize",
            "revocation_endpoint": "/oauth2/revoke",
            "introspection_endpoint": "/oauth2/introspect",
            "end_session_endpoint": "/oauth2/logout",
            "pushed_authorization_request_endpoint": "/oauth2/par",
        }
        for key, suffix in expected_endpoints.items():
            assert oidc_body[key] == f"{test_settings.issuer}{suffix}"
            assert oidc_body[key].startswith(test_settings.issuer)

        assert oidc_body["code_challenge_methods_supported"] == ["S256"]
        assert oidc_body["authorization_response_iss_parameter_supported"] is True
        assert oidc_body["client_id_metadata_document_supported"] is False

    def test_cimd_flag_reflects_settings_flag(self, test_settings):
        from authglow.api.oidc import router

        test_settings.cimd_enabled = True
        client = TestClient(_build_app(router))
        oidc = client.get("/.well-known/openid-configuration").json()
        rfc = client.get("/.well-known/oauth-authorization-server").json()
        assert oidc["client_id_metadata_document_supported"] is True
        assert rfc["client_id_metadata_document_supported"] is True

    def test_spoofed_host_headers_cannot_change_issuer_or_endpoints(self, test_settings):
        from authglow.api.oidc import router

        client = TestClient(_build_app(router))
        response = client.get(
            "/.well-known/openid-configuration",
            headers={
                "Host": "evil.example.com",
                "X-Forwarded-Host": "evil.example.com",
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Prefix": "/evil",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["issuer"] == test_settings.issuer
        assert body["authorization_endpoint"].startswith(test_settings.issuer)
        assert body["jwks_uri"].startswith(test_settings.issuer)


class TestDiscoveryPathMatrix:
    @pytest.mark.parametrize(
        "issuer,expected_oidc,expected_rfc",
        [
            ("http://localhost:8000", "/.well-known/openid-configuration", "/.well-known/oauth-authorization-server"),
            ("https://auth.example.com/tenant", "/tenant/.well-known/openid-configuration", "/.well-known/oauth-authorization-server/tenant"),
            ("https://auth.example.com/a/b", "/a/b/.well-known/openid-configuration", "/.well-known/oauth-authorization-server/a/b"),
        ],
    )
    def test_spec_paths_served_for_each_issuer_shape(
        self, test_settings, issuer, expected_oidc, expected_rfc
    ):
        from authglow.api.oidc import router

        test_settings.issuer = issuer
        client = TestClient(_build_app(router))

        oidc = client.get(expected_oidc)
        rfc = client.get(expected_rfc)
        assert oidc.status_code == 200, oidc.text
        assert rfc.status_code == 200, rfc.text
        assert oidc.json() == rfc.json()
        assert oidc.json()["issuer"] == issuer
        assert oidc.json()["authorization_endpoint"] == f"{issuer}/oauth2/authorize"
        assert oidc.json()["jwks_uri"] == f"{issuer}/.well-known/jwks.json"

    def test_wrong_well_known_variants_404_no_path_issuer(self, test_settings):
        from authglow.api.oidc import router

        client = TestClient(_build_app(router))
        for path in (
            "/tenant/.well-known/openid-configuration",
            "/.well-known/openid-configuration/tenant",
            "/.well-known/openid-configuration/",
            "/.well-known/oauth-authorization-server/tenant",
            "/.well-known/oauth-authorization-server/",
            "/.well-known/jwks.json/extra",
        ):
            response = client.get(path)
            assert response.status_code == 404, f"{path}: {response.status_code} {response.text}"

    def test_wrong_well_known_variants_404_path_issuer(self, test_settings):
        from authglow.api.oidc import router

        test_settings.issuer = "https://auth.example.com/tenant"
        client = TestClient(_build_app(router))
        for path in (
            "/.well-known/openid-configuration",
            "/.well-known/oauth-authorization-server",
            "/.well-known/oauth-authorization-server/other",
            "/.well-known/oauth-authorization-server/tenant/extra",
            "/other/.well-known/openid-configuration",
            "/tenant/.well-known/openid-configuration/extra",
        ):
            response = client.get(path)
            assert response.status_code == 404, f"{path}: {response.status_code} {response.text}"


class TestReverseProxyPathPrefix:
    def test_forwarded_prefix_is_reachable_for_discovery_and_endpoints(self, test_settings):
        from authglow.api.oidc import router

        test_settings.issuer = "https://auth.example.com/tenant"
        app = _build_app(router, with_prefix_middleware=test_settings)

        @app.get("/oauth2/ping")
        async def ping():
            return {"ok": True}

        client = TestClient(app)
        oidc = client.get("/tenant/.well-known/openid-configuration")
        rfc = client.get("/.well-known/oauth-authorization-server/tenant")
        ping_res = client.get("/tenant/oauth2/ping")

        assert oidc.status_code == 200, oidc.text
        assert rfc.status_code == 200, rfc.text
        assert ping_res.status_code == 200, ping_res.text
        assert oidc.json()["issuer"] == "https://auth.example.com/tenant"
        assert oidc.json()["authorization_endpoint"] == (
            "https://auth.example.com/tenant/oauth2/authorize"
        )
        assert oidc.json() == rfc.json()
        assert client.get("/other/.well-known/openid-configuration").status_code == 404

    def test_asgi_root_path_deployment(self, test_settings):
        from authglow.api.oidc import router

        test_settings.issuer = "https://auth.example.com/tenant"
        app = _build_app(router, root_path="/tenant")
        client = TestClient(app)

        # Proxy strips /tenant before forwarding: app sees the root-relative path.
        oidc = client.get("/.well-known/openid-configuration")
        rfc = client.get("/.well-known/oauth-authorization-server/tenant")
        assert oidc.status_code == 200, oidc.text
        assert rfc.status_code == 200, rfc.text
        assert oidc.json() == rfc.json()
        assert oidc.json()["issuer"] == "https://auth.example.com/tenant"
        # Wrong variants still 404.
        assert client.get("/.well-known/oauth-authorization-server").status_code == 404
        assert client.get("/.well-known/openid-configuration/tenant").status_code == 404
