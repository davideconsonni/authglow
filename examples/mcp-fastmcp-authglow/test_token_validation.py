"""Token-validation matrix for the AuthGlow FastMCP example.

Covers the positive path and the failure cases required by the specification:
audience/issuer/expiry/signature/scope failures, JOSE ``typ`` enforcement
(including a correctly signed token with valid claims but ``typ=JWT``),
``cnf`` rejection, legacy tokens without ``resource``, JWKS-unreachable
fail-closed behavior, and the documented offline limitation for
revoked-but-unexpired access tokens.
"""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import JWTVerifier
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))

from server import build_auth  # noqa: E402
from verifier import TypEnforcingJWTVerifier  # noqa: E402

ISSUER = "http://localhost:8000"
PUBLIC_BASE = "http://localhost:9000"
AUDIENCE = "http://localhost:9000/mcp"
SCOPE = "mcp:tools"
KID = "test-kid"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _int_to_b64(n: int) -> str:
    return _b64url(n.to_bytes((n.bit_length() + 7) // 8, "big"))


def _generate_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwks_for(key: rsa.RSAPrivateKey, kid: str = KID) -> Dict[str, Any]:
    numbers = key.public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": kid,
                "n": _int_to_b64(numbers.n),
                "e": _int_to_b64(numbers.e),
            }
        ]
    }


@contextmanager
def _jwks_server(jwks: Dict[str, Any], status: int = 200) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
            if self.path != "/.well-known/jwks.json":
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(jwks).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/.well-known/jwks.json"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _sign_token(
    key: rsa.RSAPrivateKey,
    *,
    claims: Optional[Dict[str, Any]] = None,
    typ: Optional[str] = "at+jwt",
    kid: str = KID,
) -> str:
    header: Dict[str, Any] = {"alg": "RS256", "kid": kid}
    if typ is not None:
        header["typ"] = typ
    if claims is None:
        claims = _claims()
    header_segment = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    claims_segment = _b64url(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_segment}.{claims_segment}".encode("ascii")
    signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header_segment}.{claims_segment}.{_b64url(signature)}"


def _claims(**overrides: Any) -> Dict[str, Any]:
    now = int(time.time())
    claims: Dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user-123",
        "client_id": "mcp-client-123",
        "azp": "mcp-client-123",
        "scope": SCOPE,
        "iat": now - 60,
        "exp": now + 300,
        "jti": "jti-123",
    }
    claims.update(overrides)
    return claims


def _without(claims: Dict[str, Any], key: str) -> Dict[str, Any]:
    copy = dict(claims)
    copy.pop(key, None)
    return copy


def _verifier(jwks_uri: str) -> TypEnforcingJWTVerifier:
    inner = JWTVerifier(
        jwks_uri=jwks_uri,
        issuer=ISSUER,
        audience=AUDIENCE,
        algorithm="RS256",
    )
    return TypEnforcingJWTVerifier(inner)


def _verify(verifier: TypEnforcingJWTVerifier, token: str) -> Any:
    return asyncio.run(verifier.verify_token(token))


def _post_mcp(token: Optional[str], jwks_uri: Optional[str] = None) -> Any:
    auth = build_auth(
        issuer=ISSUER,
        public_base=PUBLIC_BASE,
        audience=AUDIENCE,
        scopes=[SCOPE],
        jwks_uri=jwks_uri,
    )
    test_mcp = FastMCP("test", auth=auth)
    app = test_mcp.http_app(
        path="/mcp",
        auth=auth,
        host_origin_protection=False,
    )
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "token-validation-test", "version": "1"},
        },
    }
    with TestClient(app) as client:
        return client.post("/mcp", headers=headers, json=payload)


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return _generate_key()


@pytest.fixture()
def jwks_url(signing_key: rsa.RSAPrivateKey) -> Iterator[str]:
    with _jwks_server(_jwks_for(signing_key)) as url:
        yield url


def test_valid_bound_token_is_accepted(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key)
    access = _verify(_verifier(jwks_url), token)
    assert access is not None
    assert access.scopes == [SCOPE]


def test_application_at_jwt_typ_is_accepted(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, typ="application/at+jwt")
    assert _verify(_verifier(jwks_url), token) is not None


def test_typ_comparison_is_case_insensitive(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, typ="Application/AT+JWT")
    assert _verify(_verifier(jwks_url), token) is not None


def test_typ_jwt_with_valid_signature_and_claims_is_rejected(
    signing_key: rsa.RSAPrivateKey, jwks_url: str
) -> None:
    token = _sign_token(signing_key, typ="JWT")
    assert _verify(_verifier(jwks_url), token) is None


def test_missing_typ_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, typ=None)
    assert _verify(_verifier(jwks_url), token) is None


def test_other_typ_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, typ="id+jwt")
    assert _verify(_verifier(jwks_url), token) is None


def test_cnf_claim_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, claims=_claims(cnf={"jkt": "thumbprint"}))
    assert _verify(_verifier(jwks_url), token) is None


def test_wrong_audience_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, claims=_claims(aud="https://other.example/mcp"))
    assert _verify(_verifier(jwks_url), token) is None


def test_absent_audience_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, claims=_without(_claims(), "aud"))
    assert _verify(_verifier(jwks_url), token) is None


def test_wrong_issuer_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, claims=_claims(iss="https://other-issuer.example"))
    assert _verify(_verifier(jwks_url), token) is None


def test_expired_token_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key, claims=_claims(exp=int(time.time()) - 10))
    assert _verify(_verifier(jwks_url), token) is None


def test_bad_signature_is_rejected(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    attacker_key = _generate_key()
    token = _sign_token(attacker_key)
    assert _verify(_verifier(jwks_url), token) is None


def test_token_for_another_resource_is_rejected(
    signing_key: rsa.RSAPrivateKey, jwks_url: str
) -> None:
    token = _sign_token(signing_key, claims=_claims(aud="https://mcp.other.example/mcp"))
    assert _verify(_verifier(jwks_url), token) is None


def test_missing_scope_is_rejected_with_403_insufficient_scope(
    signing_key: rsa.RSAPrivateKey, jwks_url: str
) -> None:
    token = _sign_token(signing_key, claims=_claims(scope="read"))
    auth = build_auth(
        issuer=ISSUER,
        public_base=PUBLIC_BASE,
        audience=AUDIENCE,
        scopes=[SCOPE],
        jwks_uri=jwks_url,
    )
    test_mcp = FastMCP("test", auth=auth)
    app = test_mcp.http_app(path="/mcp", auth=auth, host_origin_protection=False)
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers.get("www-authenticate", "")
    assert f'scope="{SCOPE}"' in response.headers.get("www-authenticate", "")


def test_legacy_token_without_resource_is_rejected_by_mcp_server(
    signing_key: rsa.RSAPrivateKey, jwks_url: str
) -> None:
    legacy_token = _sign_token(
        signing_key,
        typ="JWT",
        claims=_claims(aud="legacy-oauth-client", scope="openid profile"),
    )
    assert _verify(_verifier(jwks_url), legacy_token) is None

    response = _post_mcp(legacy_token, jwks_url)
    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers.get("www-authenticate", "")

    # Even with an at+jwt header, a legacy client_id audience is rejected.
    legacy_audience_with_typ = _sign_token(
        signing_key,
        typ="at+jwt",
        claims=_claims(aud="legacy-oauth-client"),
    )
    assert _verify(_verifier(jwks_url), legacy_audience_with_typ) is None


def test_revoked_but_unexpired_token_is_accepted_offline_until_exp(
    signing_key: rsa.RSAPrivateKey, jwks_url: str
) -> None:
    """Documented offline residual: JWKS-only verification cannot see revocation.

    AuthGlow revokes a ``jti`` or refresh/consent live policy server-side, but an
    already-issued offline JWT remains valid until ``exp`` (spec §3.8, §13.2).
    Resource Servers needing immediate revocation must introspect and reject
    ``active: false`` (fail closed on introspection errors). The token shape is
    unchanged by revocation, so the offline verifier accepts it while unexpired.
    """
    token = _sign_token(signing_key, claims=_claims(exp=int(time.time()) + 300))
    assert _verify(_verifier(jwks_url), token) is not None


def test_jwks_unreachable_rejects_token(signing_key: rsa.RSAPrivateKey) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]
    verifier = _verifier(f"http://127.0.0.1:{unused_port}/.well-known/jwks.json")
    token = _sign_token(signing_key)
    assert _verify(verifier, token) is None


def test_jwks_http_error_rejects_token(signing_key: rsa.RSAPrivateKey) -> None:
    with _jwks_server(_jwks_for(signing_key), status=503) as url:
        token = _sign_token(signing_key)
        assert _verify(_verifier(url), token) is None


def test_missing_bearer_token_returns_401_prm_challenge() -> None:
    response = _post_mcp(None)
    assert response.status_code == 401
    challenge = response.headers.get("www-authenticate", "")
    assert 'resource_metadata="http://localhost:9000/.well-known/oauth-protected-resource/mcp"' in challenge
    assert f'scope="{SCOPE}"' in challenge


def test_valid_token_reaches_mcp_endpoint(signing_key: rsa.RSAPrivateKey, jwks_url: str) -> None:
    token = _sign_token(signing_key)
    auth = build_auth(
        issuer=ISSUER,
        public_base=PUBLIC_BASE,
        audience=AUDIENCE,
        scopes=[SCOPE],
        jwks_uri=jwks_url,
    )
    test_mcp = FastMCP("test", auth=auth)
    app = test_mcp.http_app(path="/mcp", auth=auth, host_origin_protection=False)
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
        )
    assert response.status_code == 200
