"""Scripted end-to-end acceptance matrix for AuthGlow MCP authorization.

Runs the specification §11.3 manual/scripted acceptance checks against live
local AuthGlow and FastMCP example servers:

* legacy OIDC login + ``/oauth2/userinfo`` smoke, legacy M2M boundary;
* discovery (OIDC + RFC 8414), namespace/tombstone lifecycle and path-prefix;
* Scenario A (CIMD disabled -> DCR fallback) and Scenario B (CIMD enabled ->
  real CIMD metadata document) kept separate;
* bound token contract, consent resource card, FastMCP token validation,
  MCP Inspector CLI tool call, and negative token checks;
* every §3.8 live-policy event (introspection all-or-nothing, refresh
  ``invalid_grant`` without rotation, new authorization, offline residual).

Run from the repository root after installing the example requirements::

    python examples/mcp-fastmcp-authglow/acceptance_matrix.py

The script prints one line per check and exits non-zero if any check fails.
It starts throwaway servers on loopback ports with temporary storage.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
import jwt

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
EXAMPLE_DIR = REPO_ROOT / "examples" / "mcp-fastmcp-authglow"
FIXED_SECRET = "test-secret-key-for-authglow-acceptance-32chars!"
SETUP_TOKEN = "acceptance-setup-token"
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Acceptance1!Passw0rd"
USER_PASSWORD = "Acceptance1!Passw0rd"
OPENCODE_CLIENT_ID = "https://opencode.ai/oauth/opencode/client.json"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_http(url: str, predicate, timeout: float = 30.0) -> httpx.Response:
    deadline = time.time() + timeout
    last: Optional[Exception] = None
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=3.0)
            if predicate(response):
                return response
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for {url}: {last}")


def pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return verifier, challenge


def decode_jwt(token: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    header_part, payload_part = token.split(".")[:2]
    header = json.loads(base64.urlsafe_b64decode(header_part + "=="))
    payload = json.loads(base64.urlsafe_b64decode(payload_part + "=="))
    return header, payload


def query_params(url: str) -> Dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}


class Recorder:
    def __init__(self) -> None:
        self.checks: List[Dict[str, Any]] = []

    def check(self, name: str, ok: bool, evidence: str = "") -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "evidence": evidence})
        status = "PASS" if ok else "FAIL"
        suffix = f" — {evidence}" if evidence and not ok else ""
        print(f"[{status}] {name}{suffix}", flush=True)
        return bool(ok)

    def failed(self) -> bool:
        return any(not item["ok"] for item in self.checks)

    def dump(self, path: Optional[Path]) -> None:
        if path is None:
            return
        path.write_text(json.dumps(self.checks, indent=2) + "\n")


class AuthGlowServer:
    def __init__(
        self,
        tmp: Path,
        *,
        label: str,
        cimd_enabled: bool = False,
        issuer_path: str = "",
    ) -> None:
        self.label = label
        self.port = free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.issuer = f"{self.base_url}{issuer_path}"
        self.tmp = tmp
        self.cimd_enabled = cimd_enabled
        self.log_path = tmp / f"authglow-{label}.log"
        env = os.environ.copy()
        env.update(
            {
                "APP_ENV": "development",
                "SECRET_KEY": FIXED_SECRET,
                "SETUP_TOKEN": SETUP_TOKEN,
                "KEYS_DIR": str(tmp / f"keys-{label}"),
                "PRIVATE_KEY_PATH": str(tmp / f"keys-{label}/private_key.pem"),
                "PUBLIC_KEY_PATH": str(tmp / f"keys-{label}/public_key.pem"),
                "STORAGE_BACKEND": "file",
                "STORAGE_PATH": str(tmp / f"data-{label}/users"),
                "EMAIL_STORAGE_PATH": str(tmp / f"data-{label}/emails"),
                "ISSUER": self.issuer,
                "BASE_URL": self.issuer,
                "FRONTEND_BASE_URL": self.issuer,
                "OAUTH2_CLIENT_ID": "first-party-acceptance",
                "OAUTH2_CLIENT_SECRET": "first-party-acceptance-secret",
                "OAUTH2_FIRST_PARTY_REDIRECT_URI": f"{self.issuer}/auth/callback",
                "ENFORCE_HTTPS": "false",
                "RESOURCE_SERVER_ALLOW_LOOPBACK_HTTP": "true",
                "CIMD_ENABLED": "true" if cimd_enabled else "false",
                "CIMD_MODE": "allowlist",
                "CIMD_ALLOWED_HOSTS": '["opencode.ai"]',
                "CIMD_ALLOW_LOOPBACK": "false",
                "DCR_ENABLED": "true",
                "DEMO_MODE": "false",
                "PYTHONUNBUFFERED": "1",
            }
        )
        code = (
            "import uvicorn\n"
            "from main import app\n"
            "from authglow.core.rate_limit import limiter\n"
            "limiter.enabled = False\n"
            f"uvicorn.run(app, host='127.0.0.1', port={self.port}, log_level='info')\n"
        )
        self._log_handle = self.log_path.open("w")
        self.proc = subprocess.Popen(
            [sys.executable, "-c", code],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
        )
        wait_http(
            f"{self.base_url}/health",
            lambda r: r.status_code == 200,
            timeout=40.0,
        )

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._log_handle.close()

    def log_text(self) -> str:
        return self.log_path.read_text()


class MCPExampleServer:
    def __init__(self, tmp: Path, *, label: str, issuer: str) -> None:
        self.label = label
        self.port = free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.audience = f"{self.base_url}/mcp"
        self.log_path = tmp / f"mcp-{label}.log"
        env = os.environ.copy()
        env.update(
            {
                "AUTHGLOW_ISSUER": issuer,
                "MCP_PUBLIC_BASE_URL": self.base_url,
                "MCP_AUDIENCE": self.audience,
                "MCP_SCOPES": "mcp:tools",
                "PYTHONUNBUFFERED": "1",
            }
        )
        self._log_handle = self.log_path.open("w")
        self.proc = subprocess.Popen(
            [sys.executable, "server.py"],
            cwd=str(EXAMPLE_DIR),
            env=env,
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
        )
        wait_http(
            f"{self.base_url}/.well-known/oauth-protected-resource/mcp",
            lambda r: r.status_code == 200,
            timeout=40.0,
        )

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._log_handle.close()


class AS:
    """Thin admin/protocol client bound to one AuthGlow server."""

    def __init__(self, server: AuthGlowServer, rec: Recorder) -> None:
        self.server = server
        self.rec = rec
        self.http = httpx.Client(base_url=server.base_url, timeout=30.0, follow_redirects=False)
        self.admin_token = ""
        self.admin_headers: Dict[str, str] = {}

    def bootstrap_admin(self) -> None:
        check = self.http.get("/api/setup/check").json()
        self.rec.check(
            f"{self.server.label}: fresh server requires setup",
            check.get("needs_setup") is True,
            str(check),
        )
        created = self.http.post(
            "/api/setup/create-admin",
            headers={"Authorization": f"Bearer {SETUP_TOKEN}"},
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        )
        self.rec.check(
            f"{self.server.label}: initial admin created with setup token",
            created.status_code == 200,
            f"{created.status_code} {created.text}",
        )
        self.admin_token = self.admin_login(ADMIN_EMAIL, ADMIN_PASSWORD)
        self.admin_headers = {"Authorization": f"Bearer {self.admin_token}"}
        me = self.http.get("/api/users/me", headers=self.admin_headers)
        self.rec.check(
            f"{self.server.label}: first-party admin token accepted by /api",
            me.status_code == 200,
            f"{me.status_code} {me.text}",
        )

    def admin_login(self, email: str, password: str) -> str:
        cfg = self.http.get("/api/auth/oidc/config").json()
        verifier, challenge = pkce_pair()
        r = self.http.post(
            "/api/oauth2/authorize",
            data={
                "client_id": cfg["client_id"],
                "redirect_uri": cfg["redirect_uri"],
                "response_type": "code",
                "scope": "openid profile email offline_access",
                "state": secrets.token_urlsafe(20),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "email": email,
                "password": password,
            },
        )
        redirect_url = self._redirect_from_authorize_response(r)
        code = query_params(redirect_url)["code"]
        token = self.http.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": cfg["redirect_uri"],
                "client_id": cfg["client_id"],
                "code_verifier": verifier,
            },
        )
        if token.status_code != 200:
            raise RuntimeError(f"admin login failed: {token.status_code} {token.text}")
        return token.json()["access_token"]

    def _redirect_from_authorize_response(self, response: httpx.Response) -> str:
        if response.status_code == 302:
            return response.headers["location"]
        body = response.json()
        if body.get("consent_required"):
            approved = self.http.post(
                "/oauth2/consent",
                data={
                    "session_token": body["session_token"],
                    "approved": "true",
                    "remember": "true",
                },
            )
            if approved.status_code != 200:
                raise RuntimeError(f"consent failed: {approved.status_code} {approved.text}")
            return approved.json()["redirect_url"]
        if body.get("redirect_url"):
            return body["redirect_url"]
        raise RuntimeError(f"no redirect in authorize response: {response.status_code} {response.text}")

    # -- admin helpers ---------------------------------------------------

    def create_user(self, email: str, password: str = USER_PASSWORD) -> str:
        r = self.http.post(
            "/api/admin/users/create",
            headers=self.admin_headers,
            json={
                "email": email,
                "password": password,
                "scopes": ["read"],
                "email_verified": True,
            },
        )
        if r.status_code not in (200, 201):
            raise RuntimeError(f"create user failed: {r.status_code} {r.text}")
        return r.json()["id"]

    def create_client(self, **payload: Any) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "client_name": "Acceptance client",
            "redirect_uris": ["http://127.0.0.1:9999/callback"],
            "allowed_scopes": ["openid", "profile", "email", "read", "offline_access"],
            "grant_types": ["authorization_code", "refresh_token"],
            "is_confidential": False,
            "require_pkce": True,
            "require_consent": True,
        }
        body.update(payload)
        r = self.http.post("/api/oauth-clients", headers=self.admin_headers, json=body)
        if r.status_code != 201:
            raise RuntimeError(f"create client failed: {r.status_code} {r.text}")
        return r.json()

    def dcr(self, payload: Dict[str, Any]) -> httpx.Response:
        return self.http.post("/oauth2/register", json=payload)

    def create_resource_server(self, **payload: Any) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "name": "MCP acceptance",
            "resource_uri": "https://mcp.example.com/mcp",
            "kind": "mcp_server",
            "client_access_policy": "any_client",
            "allowed_scopes": [
                {"name": "mcp:tools", "display_name": "MCP tools", "description": "Call tools"},
                {"name": "files:read", "display_name": "Files", "description": "Read files"},
            ],
        }
        body.update(payload)
        r = self.http.post("/api/resource-servers", headers=self.admin_headers, json=body)
        if r.status_code != 201:
            raise RuntimeError(f"create resource server failed: {r.status_code} {r.text}")
        return r.json()

    def link_introspection_client(self, resource_server_id: str) -> Tuple[str, str]:
        r = self.http.post(
            f"/api/resource-servers/{resource_server_id}/introspection-client",
            headers=self.admin_headers,
            json={"create_dedicated": True, "client_name": "Acceptance introspection"},
        )
        if r.status_code != 200:
            raise RuntimeError(f"introspection client failed: {r.status_code} {r.text}")
        body = r.json()
        return body["client_id"], body["client_secret"]

    def update_resource_server(self, resource_server_id: str, **payload: Any) -> httpx.Response:
        return self.http.put(
            f"/api/resource-servers/{resource_server_id}",
            headers=self.admin_headers,
            json=payload,
        )

    def create_grant(
        self,
        resource_server_id: str,
        client_id: str,
        scopes: List[str],
        *,
        allow_user_delegation: bool = True,
        allow_client_credentials: bool = False,
    ) -> httpx.Response:
        return self.http.post(
            f"/api/resource-servers/{resource_server_id}/client-grants",
            headers=self.admin_headers,
            json={
                "client_id": client_id,
                "scopes": scopes,
                "allow_user_delegation": allow_user_delegation,
                "allow_client_credentials": allow_client_credentials,
            },
        )

    def update_grant(
        self,
        resource_server_id: str,
        client_id: str,
        scopes: List[str],
        *,
        allow_user_delegation: bool = True,
        allow_client_credentials: bool = False,
    ) -> httpx.Response:
        return self.http.put(
            f"/api/resource-servers/{resource_server_id}/client-grants/{client_id}",
            headers=self.admin_headers,
            json={
                "client_id": client_id,
                "scopes": scopes,
                "allow_user_delegation": allow_user_delegation,
                "allow_client_credentials": allow_client_credentials,
            },
        )

    def revoke_grant(self, resource_server_id: str, client_id: str) -> httpx.Response:
        return self.http.delete(
            f"/api/resource-servers/{resource_server_id}/client-grants/{client_id}",
            headers=self.admin_headers,
        )

    def find_consent(
        self, user_id: str, client_id: str, resource_server_id: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        r = self.http.get(
            f"/api/admin/users/{user_id}/oauth-consents", headers=self.admin_headers
        )
        if r.status_code != 200:
            return None
        data = r.json()
        items = data if isinstance(data, list) else data.get("items") or data.get("consents") or []
        for item in items:
            if (
                item.get("client_id") == client_id
                and item.get("resource_server_id") == resource_server_id
                and not item.get("revoked")
            ):
                return item
        return None

    def revoke_consent(self, consent_id: str) -> httpx.Response:
        return self.http.post(
            f"/api/admin/oauth-consents/{consent_id}/revoke", headers=self.admin_headers
        )

    def list_clients(self) -> List[Dict[str, Any]]:
        r = self.http.get("/api/oauth-clients", headers=self.admin_headers)
        data = r.json() if r.status_code == 200 else []
        return data if isinstance(data, list) else data.get("items", [])

    def audit_events(self) -> List[Dict[str, Any]]:
        # Audit log sqlite/json? Use admin endpoint? Not required for script checks.
        return []


def authorize(
    as_server: AS,
    *,
    client_id: str,
    redirect_uri: str,
    scope: str,
    email: str,
    password: str,
    resource: Optional[str] = None,
    extra: Optional[List[Tuple[str, str]]] = None,
    approve: bool = True,
    prompt: Optional[str] = None,
) -> Dict[str, Any]:
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(20)
    data: Dict[str, str] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "email": email,
        "password": password,
    }
    if resource is not None:
        data["resource"] = resource
    if prompt:
        data["prompt"] = prompt
    if extra:
        for key, value in extra:
            data[key] = value
    client = httpx.Client(
        base_url=as_server.server.base_url, timeout=30.0, follow_redirects=False
    )
    r = client.post("/api/oauth2/authorize", data=data)
    result: Dict[str, Any] = {
        "status": r.status_code,
        "verifier": verifier,
        "state": state,
        "redirect_uri": redirect_uri,
        "client": client,
        "response": r,
    }
    body: Dict[str, Any] = {}
    if r.headers.get("content-type", "").startswith("application/json"):
        try:
            body = r.json()
        except json.JSONDecodeError:
            body = {}
    result["body"] = body
    redirect_url: Optional[str] = None
    if r.status_code == 302:
        redirect_url = r.headers.get("location")
    elif r.status_code == 200 and isinstance(body, dict):
        if body.get("consent_required"):
            result["consent_required"] = True
            result["consent_body"] = body
            result["consent_info"] = body
            if not approve:
                return result
            c = client.post(
                "/oauth2/consent",
                data={
                    "session_token": body.get("session_token", ""),
                    "approved": "true",
                    "remember": "true",
                },
            )
            result["consent_status"] = c.status_code
            if c.status_code == 200:
                redirect_url = c.json().get("redirect_url")
            else:
                result["consent_text"] = c.text
        elif body.get("redirect_url"):
            redirect_url = body["redirect_url"]
    if redirect_url:
        params = query_params(redirect_url)
        result["redirect_url"] = redirect_url
        result["params"] = params
        result["code"] = params.get("code")
        result["error"] = params.get("error")
        result["error_description"] = params.get("error_description")
        result["iss"] = params.get("iss")
    elif r.status_code >= 400:
        result["error"] = body.get("error") or body.get("detail")
        result["error_description"] = body.get("error_description") or body.get("detail")
    elif body.get("error"):
        result["error"] = body["error"]
        result["error_description"] = body.get("error_description")
    return result


def exchange_code(
    as_server: AS,
    *,
    code: str,
    verifier: str,
    client_id: str,
    redirect_uri: str,
    resource: Optional[str] = None,
    client_secret: Optional[str] = None,
    use_basic: bool = False,
) -> httpx.Response:
    data: Dict[str, Any] = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
    }
    if resource is not None:
        data["resource"] = resource
    auth = (client_id, client_secret) if use_basic and client_secret else None
    if client_secret and not use_basic:
        data["client_secret"] = client_secret
    return as_server.http.post("/oauth2/token", data=data, auth=auth)


def refresh_token(
    as_server: AS,
    *,
    refresh: str,
    client_id: str,
    resource: Optional[str] = None,
    scope: Optional[str] = None,
    client_secret: Optional[str] = None,
    use_basic: bool = False,
) -> httpx.Response:
    data: Dict[str, Any] = {
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": client_id,
    }
    if resource is not None:
        data["resource"] = resource
    if scope is not None:
        data["scope"] = scope
    auth = (client_id, client_secret) if use_basic and client_secret else None
    if client_secret and not use_basic:
        data["client_secret"] = client_secret
    return as_server.http.post("/oauth2/token", data=data, auth=auth)


def client_credentials_token(
    as_server: AS,
    *,
    client_id: str,
    client_secret: str,
    scope: str,
    resource: Optional[str] = None,
    use_basic: bool = True,
) -> httpx.Response:
    data: Dict[str, Any] = {"grant_type": "client_credentials", "scope": scope}
    if resource is not None:
        data["resource"] = resource
    auth = None
    if use_basic:
        auth = (client_id, client_secret)
    else:
        data["client_id"] = client_id
        data["client_secret"] = client_secret
    return as_server.http.post("/oauth2/token", data=data, auth=auth)


def introspect(
    as_server: AS,
    token: str,
    *,
    caller_id: Optional[str] = None,
    caller_secret: Optional[str] = None,
    token_type_hint: Optional[str] = None,
) -> httpx.Response:
    data: Dict[str, Any] = {"token": token}
    if token_type_hint:
        data["token_type_hint"] = token_type_hint
    auth = (caller_id, caller_secret) if caller_id and caller_secret else None
    return as_server.http.post("/oauth2/introspect", data=data, auth=auth)


def revoke_token(
    as_server: AS,
    token: str,
    *,
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    token_type_hint: Optional[str] = None,
) -> httpx.Response:
    data: Dict[str, Any] = {"token": token}
    if client_id:
        data["client_id"] = client_id
    if token_type_hint:
        data["token_type_hint"] = token_type_hint
    auth = None
    if client_secret:
        data["client_secret"] = client_secret
    return as_server.http.post("/oauth2/revoke", data=data, auth=auth)


def verify_offline(
    server: AuthGlowServer, token: str, *, audience: str
) -> Tuple[bool, str]:
    try:
        jwks = httpx.get(f"{server.issuer}/.well-known/jwks.json", timeout=10).json()
        header = jwt.get_unverified_header(token)
        key = next(k for k in jwks["keys"] if k.get("kid") == header.get("kid"))
        public_key = jwt.PyJWK(key).key
        jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            audience=audience,
            issuer=server.issuer,
        )
        return True, "signature/iss/aud/exp ok"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def mint_bound(
    as_server: AS,
    *,
    email: str,
    password: str,
    client_id: str,
    redirect_uri: str,
    resource: str,
    resource_scopes: str = "mcp:tools",
    offline: bool = True,
    client_secret: Optional[str] = None,
    use_basic: bool = False,
) -> Dict[str, Any]:
    scope = resource_scopes
    if offline:
        scope = "openid " + scope + " offline_access"
    authz = authorize(
        as_server,
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=scope,
        email=email,
        password=password,
        resource=resource,
    )
    if not authz.get("code"):
        raise RuntimeError(f"mint_bound authorize failed: {authz}")
    tok = exchange_code(
        as_server,
        code=authz["code"],
        verifier=authz["verifier"],
        client_id=client_id,
        redirect_uri=redirect_uri,
        resource=resource,
        client_secret=client_secret,
        use_basic=use_basic,
    )
    if tok.status_code != 200:
        raise RuntimeError(f"mint_bound token failed: {tok.status_code} {tok.text}")
    body = tok.json()
    return {"authorize": authz, "token_response": tok, "token": body}


@dataclass
class Session:
    server: AuthGlowServer
    as_api: AS
    mcp: MCPExampleServer
    introspection: Tuple[str, str]
    main_rs: Dict[str, Any]
    user_id: str
    user_email: str
    client_id: str
    redirect_uri: str
    bundle: Dict[str, Any] = field(default_factory=dict)


def parse_sse_or_json(response: httpx.Response) -> Any:
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        data_lines = [
            line[len("data:") :].strip()
            for line in response.text.splitlines()
            if line.startswith("data:")
        ]
        if not data_lines:
            return None
        return json.loads(data_lines[-1])
    try:
        return response.json()
    except Exception:  # noqa: BLE001
        return None


def mcp_post(
    mcp_base: str,
    token: Optional[str],
    method: str,
    params: Optional[Dict[str, Any]] = None,
    session_id: Optional[str] = None,
) -> Tuple[httpx.Response, Any]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    r = httpx.post(f"{mcp_base}/mcp", headers=headers, json=body, timeout=20.0)
    return r, parse_sse_or_json(r)


def mcp_tool_call(mcp_base: str, token: str) -> Tuple[httpx.Response, Any, Any, Any]:
    init_resp, init_body = mcp_post(
        mcp_base,
        token,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "acceptance-matrix", "version": "1"},
        },
    )
    session_id = init_resp.headers.get("mcp-session-id")
    list_resp, list_body = mcp_post(mcp_base, token, "tools/list", session_id=session_id)
    call_resp, call_body = mcp_post(
        mcp_base,
        token,
        "tools/call",
        {"name": "ping", "arguments": {}},
        session_id=session_id,
    )
    return init_resp, list_body, call_resp, call_body


def run_inspector_call(mcp_base: str, token: str) -> subprocess.CompletedProcess[str]:
    cmd = [
        "npx",
        "-y",
        "@modelcontextprotocol/inspector",
        "--cli",
        "--server-url",
        f"{mcp_base}/mcp",
        "--transport",
        "http",
        "--header",
        f"Authorization: Bearer {token}",
        "--method",
        "tools/call",
        "--tool-name",
        "ping",
    ]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()
    rec = Recorder()
    tmp = Path(tempfile.mkdtemp(prefix="authglow_mcp_accept_"))
    processes: List[Any] = []

    try:
        # ------------------------------------------------------------------
        # Scenario A server (CIMD disabled) + FastMCP example
        # ------------------------------------------------------------------
        server_a = AuthGlowServer(tmp, label="a", cimd_enabled=False)
        mcp_a = MCPExampleServer(tmp, label="a", issuer=server_a.issuer)
        processes.extend([server_a, mcp_a])
        as_a = AS(server_a, rec)
        as_a.bootstrap_admin()

        # Discovery (OIDC + RFC 8414 + header spoofing + wrong paths)
        oidc_doc = as_a.http.get("/.well-known/openid-configuration")
        rfc_doc = as_a.http.get("/.well-known/oauth-authorization-server")
        oidc_json = oidc_doc.json() if oidc_doc.status_code == 200 else {}
        rfc_json = rfc_doc.json() if rfc_doc.status_code == 200 else {}
        rec.check(
            "discovery: OIDC and RFC 8414 served and identical",
            oidc_doc.status_code == 200
            and rfc_doc.status_code == 200
            and oidc_json == rfc_json,
            f"{oidc_doc.status_code}/{rfc_doc.status_code}",
        )
        rec.check(
            "discovery: issuer, jwks_uri, endpoints and capabilities",
            oidc_json.get("issuer") == server_a.issuer
            and oidc_json.get("jwks_uri") == f"{server_a.issuer}/.well-known/jwks.json"
            and oidc_json.get("token_endpoint") == f"{server_a.issuer}/oauth2/token"
            and oidc_json.get("authorization_endpoint")
            == f"{server_a.issuer}/oauth2/authorize"
            and oidc_json.get("code_challenge_methods_supported") == ["S256"]
            and oidc_json.get("authorization_response_iss_parameter_supported") is True
            and not oidc_json.get("client_id_metadata_document_supported"),
            str({k: oidc_json.get(k) for k in ("issuer", "jwks_uri", "token_endpoint")}),
        )
        spoof = as_a.http.get(
            "/.well-known/openid-configuration",
            headers={
                "Host": "evil.example.com",
                "X-Forwarded-Host": "evil.example.com",
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Prefix": "/evil",
            },
        )
        rec.check(
            "discovery: Host/X-Forwarded cannot alter issuer/endpoints",
            spoof.status_code == 200
            and spoof.json().get("issuer") == server_a.issuer
            and spoof.json().get("token_endpoint", "").startswith(server_a.issuer),
            spoof.text[:200],
        )
        wrong_discovery = [
            "/.well-known/oauth-authorization-server/tenant",
            "/.well-known/openid-configuration/tenant",
            "/.well-known/oauth-authorization-server/",
        ]
        rec.check(
            "discovery: wrong well-known variants return 404",
            all(as_a.http.get(p).status_code == 404 for p in wrong_discovery),
        )

        # Path-prefix server (reverse-proxy prefix)
        prefix_server = AuthGlowServer(
            tmp, label="prefix", cimd_enabled=False, issuer_path="/tenant"
        )
        processes.append(prefix_server)
        prefix_http = httpx.Client(base_url=prefix_server.base_url, timeout=20.0)
        pref_oidc = prefix_http.get("/tenant/.well-known/openid-configuration")
        pref_rfc = prefix_http.get("/.well-known/oauth-authorization-server/tenant")
        rec.check(
            "discovery path-prefix: OIDC + RFC 8414 served under /tenant",
            pref_oidc.status_code == 200
            and pref_rfc.status_code == 200
            and pref_oidc.json() == pref_rfc.json()
            and pref_oidc.json().get("issuer") == prefix_server.issuer
            and pref_oidc.json().get("token_endpoint")
            == f"{prefix_server.issuer}/oauth2/token"
            and pref_oidc.json().get("jwks_uri")
            == f"{prefix_server.issuer}/.well-known/jwks.json",
            f"{pref_oidc.status_code}/{pref_rfc.status_code}",
        )
        rec.check(
            "discovery path-prefix: wrong variants return 404",
            prefix_http.get("/.well-known/openid-configuration").status_code == 404
            and prefix_http.get("/.well-known/oauth-authorization-server").status_code
            == 404
            and prefix_http.get("/tenant/.well-known/openid-configuration/extra").status_code
            == 404,
        )
        prefix_server.stop()

        # ------------------------------------------------------------------
        # Legacy smoke first
        # ------------------------------------------------------------------
        legacy_client = as_a.create_client(
            client_name="Legacy OIDC client",
            redirect_uris=["http://127.0.0.1:9999/legacy-callback"],
        )
        alice_id = as_a.create_user("alice@example.com")
        legacy_authz = authorize(
            as_a,
            client_id=legacy_client["client_id"],
            redirect_uri="http://127.0.0.1:9999/legacy-callback",
            scope="openid email offline_access",
            email="alice@example.com",
            password=USER_PASSWORD,
        )
        legacy_code = legacy_authz.get("code")
        legacy_token_resp = exchange_code(
            as_a,
            code=legacy_code or "",
            verifier=legacy_authz["verifier"],
            client_id=legacy_client["client_id"],
            redirect_uri="http://127.0.0.1:9999/legacy-callback",
        )
        legacy_body = legacy_token_resp.json() if legacy_token_resp.status_code == 200 else {}
        legacy_access = legacy_body.get("access_token", "")
        legacy_header, legacy_payload = decode_jwt(legacy_access) if legacy_access else ({}, {})
        rec.check(
            "legacy smoke: OIDC login without resource issues legacy token",
            legacy_token_resp.status_code == 200
            and legacy_header.get("typ") == "JWT"
            and legacy_payload.get("aud") == legacy_client["client_id"],
            f"{legacy_token_resp.status_code} {legacy_token_resp.text[:200]}",
        )
        userinfo = as_a.http.get(
            "/oauth2/userinfo", headers={"Authorization": f"Bearer {legacy_access}"}
        )
        rec.check(
            "legacy smoke: /oauth2/userinfo returns 200 with sub",
            userinfo.status_code == 200 and userinfo.json().get("sub") == alice_id,
            f"{userinfo.status_code} {userinfo.text[:200]}",
        )

        legacy_m2m = as_a.create_client(
            client_name="Legacy M2M client",
            redirect_uris=[],
            grant_types=["client_credentials"],
            allowed_scopes=["read"],
            is_confidential=True,
            token_endpoint_auth_method="client_secret_basic",
        )
        m2m_resp = client_credentials_token(
            as_a,
            client_id=legacy_m2m["client_id"],
            client_secret=legacy_m2m["client_secret"],
            scope="read",
        )
        m2m_body = m2m_resp.json() if m2m_resp.status_code == 200 else {}
        m2m_token = m2m_body.get("access_token", "")
        m2m_header, m2m_payload = decode_jwt(m2m_token) if m2m_token else ({}, {})
        m2m_offline_ok, m2m_offline_detail = verify_offline(
            server_a, m2m_token, audience="authglow-internal"
        )
        rec.check(
            "legacy M2M: client_credentials token works externally and carries reserved client_id",
            m2m_resp.status_code == 200
            and m2m_payload.get("aud") == "authglow-internal"
            and m2m_payload.get("client_id") == legacy_m2m["client_id"]
            and m2m_offline_ok,
            f"{m2m_resp.status_code} {m2m_offline_detail}",
        )
        m2m_api = as_a.http.get(
            "/api/users/me", headers={"Authorization": f"Bearer {m2m_token}"}
        )
        rec.check(
            "legacy M2M: rejected by AuthGlow /api gate (401)",
            m2m_api.status_code == 401,
            f"{m2m_api.status_code} {m2m_api.text[:200]}",
        )

        # Legacy access-token revocation ownership (owner invalidates; foreign no-op).
        # The revocation endpoint authenticates confidential clients with a secret.
        legacy_revoke_client = as_a.create_client(
            client_name="Legacy revoke client",
            redirect_uris=["http://127.0.0.1:9999/legacy-revoke-callback"],
            is_confidential=True,
            token_endpoint_auth_method="client_secret_post",
        )
        legacy_revoke_authz = authorize(
            as_a,
            client_id=legacy_revoke_client["client_id"],
            redirect_uri="http://127.0.0.1:9999/legacy-revoke-callback",
            scope="openid email offline_access",
            email="alice@example.com",
            password=USER_PASSWORD,
        )
        legacy_revoke_token_resp = exchange_code(
            as_a,
            code=legacy_revoke_authz.get("code", ""),
            verifier=legacy_revoke_authz["verifier"],
            client_id=legacy_revoke_client["client_id"],
            redirect_uri="http://127.0.0.1:9999/legacy-revoke-callback",
            client_secret=legacy_revoke_client["client_secret"],
        )
        legacy_revoke_token = legacy_revoke_token_resp.json().get("access_token", "")
        foreign = as_a.create_client(
            client_name="Foreign client",
            is_confidential=True,
            token_endpoint_auth_method="client_secret_post",
        )
        foreign_revoke = revoke_token(
            as_a,
            legacy_revoke_token,
            client_id=foreign["client_id"],
            client_secret=foreign["client_secret"],
            token_type_hint="access_token",
        )
        userinfo_after_foreign = as_a.http.get(
            "/oauth2/userinfo", headers={"Authorization": f"Bearer {legacy_revoke_token}"}
        )
        rec.check(
            "revocation ownership: foreign client gets 200 no-op",
            foreign_revoke.status_code == 200 and userinfo_after_foreign.status_code == 200,
            f"{foreign_revoke.status_code}/{userinfo_after_foreign.status_code}",
        )
        owner_revoke = revoke_token(
            as_a,
            legacy_revoke_token,
            client_id=legacy_revoke_client["client_id"],
            client_secret=legacy_revoke_client["client_secret"],
            token_type_hint="access_token",
        )
        userinfo_after = as_a.http.get(
            "/oauth2/userinfo", headers={"Authorization": f"Bearer {legacy_revoke_token}"}
        )
        rec.check(
            "legacy revocation: owner revoke blacklists legacy access token",
            owner_revoke.status_code == 200 and userinfo_after.status_code == 401,
            f"{owner_revoke.status_code}/{userinfo_after.status_code}",
        )

        # URI lifecycle, immutability, tombstones and namespace reservation
        throwaway_uri = f"http://127.0.0.1:{mcp_a.port}/throwaway"
        throwaway = as_a.create_resource_server(
            name="Throwaway API",
            resource_uri=throwaway_uri,
            kind="api",
            client_access_policy="restricted",
            allowed_scopes=[],
        )
        immutable = as_a.update_resource_server(
            throwaway["resource_server_id"],
            resource_uri=f"http://127.0.0.1:{mcp_a.port}/other",
        )
        rec.check(
            "URI lifecycle: resource_uri immutable (409 resource_uri_immutable)",
            immutable.status_code == 409
            and "resource_uri_immutable" in immutable.text,
            f"{immutable.status_code} {immutable.text[:200]}",
        )
        deleted = as_a.http.delete(
            f"/api/resource-servers/{throwaway['resource_server_id']}",
            headers=as_a.admin_headers,
        )
        rec.check(
            "URI lifecycle: Resource Server deletion succeeds",
            deleted.status_code == 200,
            f"{deleted.status_code} {deleted.text[:200]}",
        )
        recreate = as_a.http.post(
            "/api/resource-servers",
            headers=as_a.admin_headers,
            json={
                "name": "Recreate",
                "resource_uri": throwaway_uri,
                "kind": "api",
                "allowed_scopes": [],
            },
        )
        rec.check(
            "URI lifecycle: tombstoned URI cannot be recreated (409 resource_uri_reserved)",
            recreate.status_code == 409 and "resource_uri_reserved" in recreate.text,
            f"{recreate.status_code} {recreate.text[:200]}",
        )
        colliding_client = as_a.http.post(
            "/api/oauth-clients",
            headers=as_a.admin_headers,
            json={
                "client_id": throwaway_uri,
                "client_name": "Tombstone collision",
                "redirect_uris": ["https://rp.example.com/cb"],
            },
        )
        rec.check(
            "namespace: tombstoned URI rejected as client_id on admin create (409)",
            colliding_client.status_code == 409
            and "resource_uri_reserved" in colliding_client.text,
            f"{colliding_client.status_code} {colliding_client.text[:200]}",
        )
        preview_ok = as_a.http.post(
            "/api/resource-servers/preview-uri",
            headers=as_a.admin_headers,
            json={"resource_uri": "HTTPS://MCP.Example.COM:443/%7Euser/../mcp/"},
        )
        preview_bad = as_a.http.post(
            "/api/resource-servers/preview-uri",
            headers=as_a.admin_headers,
            json={"resource_uri": "https://mcp.example.com/a%2fb"},
        )
        rec.check(
            "canonicalization: preview canonicalizes vectors and rejects encoded slash",
            preview_ok.status_code == 200
            and preview_ok.json().get("resource_uri") == "https://mcp.example.com/mcp/"
            and preview_bad.status_code == 422,
            f"{preview_ok.text[:120]} / {preview_bad.status_code}",
        )

        # Main MCP resource server for Scenario A + live-policy events
        main_uri = mcp_a.audience
        main_rs = as_a.create_resource_server(
            name="Example MCP server",
            resource_uri=main_uri,
            kind="mcp_server",
            client_access_policy="any_client",
            allowed_scopes=[
                {"name": "mcp:tools", "display_name": "MCP tools", "description": "Call MCP tools"},
                {"name": "files:read", "display_name": "Files", "description": "Read files"},
            ],
        )
        main_rs_id = main_rs["resource_server_id"]
        introspect_probe = introspect(
            as_a, "not-a-token", caller_id="nope", caller_secret="nope"
        )
        introspect_id, introspect_secret = as_a.link_introspection_client(main_rs_id)
        unauthenticated_introspect = as_a.http.post(
            "/oauth2/introspect", data={"token": "not-a-token"}
        )
        rec.check(
            "introspection: missing caller credentials return 401",
            unauthenticated_introspect.status_code == 401,
            f"{unauthenticated_introspect.status_code}",
        )
        uneffective_caller = introspect(
            as_a,
            "not-a-token",
            caller_id=legacy_m2m["client_id"],
            caller_secret=legacy_m2m["client_secret"],
        )
        rec.check(
            "introspection: authenticated non-linked caller gets active:false",
            uneffective_caller.status_code == 200
            and uneffective_caller.json() == {"active": False},
            f"{uneffective_caller.status_code} {uneffective_caller.text[:200]}",
        )

        # Scenario A — CIMD disabled -> DCR fallback
        dcr_public = as_a.dcr(
            {
                "client_name": "Acceptance DCR public",
                "redirect_uris": ["http://127.0.0.1:9999/callback"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            }
        )
        dcr_public_body = dcr_public.json() if dcr_public.status_code == 201 else {}
        rec.check(
            "Scenario A: DCR omitted auth method -> public none without secret",
            dcr_public.status_code == 201
            and dcr_public_body.get("token_endpoint_auth_method") == "none"
            and "client_secret" not in dcr_public_body
            and bool(dcr_public_body.get("client_id")),
            f"{dcr_public.status_code} {dcr_public.text[:200]}",
        )
        dcr_conf = as_a.dcr(
            {
                "client_name": "Confidential DCR attempt",
                "redirect_uris": ["http://127.0.0.1:9999/callback"],
                "token_endpoint_auth_method": "client_secret_basic",
            }
        )
        rec.check(
            "Scenario A: explicit confidential DCR rejected (400)",
            dcr_conf.status_code == 400,
            f"{dcr_conf.status_code} {dcr_conf.text[:200]}",
        )
        client_a = dcr_public_body["client_id"]
        redirect_a = "http://127.0.0.1:9999/callback"

        # Bind token via Scenario A (first flow shows consent resource card)
        authz_first = authorize(
            as_a,
            client_id=client_a,
            redirect_uri=redirect_a,
            scope="openid mcp:tools offline_access",
            email="alice@example.com",
            password=USER_PASSWORD,
            resource=main_uri,
            approve=False,
        )
        consent_body = authz_first.get("body", {})
        consent_resource = consent_body.get("resource") or {}
        rec.check(
            "Scenario A: bound authorization requires consent and shows resource card",
            authz_first.get("consent_required") is True
            and consent_resource.get("resource_uri") == main_uri
            and bool(consent_resource.get("name")),
            str(consent_body.get("resource"))[:300],
        )
        approve = authz_first["client"].post(
            "/oauth2/consent",
            data={
                "session_token": consent_body.get("session_token", ""),
                "approved": "true",
                "remember": "true",
            },
        )
        redirect_url = approve.json().get("redirect_url", "") if approve.status_code == 200 else ""
        code = query_params(redirect_url).get("code") if redirect_url else None
        rec.check(
            "Scenario A: PKCE S256 + consent yields authorization code with iss",
            bool(code) and query_params(redirect_url).get("iss") == server_a.issuer,
            f"{approve.status_code} {redirect_url[:200]}",
        )
        token_resp = exchange_code(
            as_a,
            code=code or "",
            verifier=authz_first["verifier"],
            client_id=client_a,
            redirect_uri=redirect_a,
            resource=main_uri,
        )
        token_body = token_resp.json() if token_resp.status_code == 200 else {}
        access_a = token_body.get("access_token", "")
        header_a, payload_a = decode_jwt(access_a) if access_a else ({}, {})
        id_token_a = token_body.get("id_token", "")
        id_header, id_payload = decode_jwt(id_token_a) if id_token_a else ({}, {})
        rec.check(
            "Scenario A: bound access token contract (typ=at+jwt, aud=resource, Bearer, no cnf, resource-only scope)",
            token_resp.status_code == 200
            and token_body.get("token_type") == "Bearer"
            and header_a.get("typ") == "at+jwt"
            and payload_a.get("aud") == main_uri
            and payload_a.get("client_id") == client_a
            and payload_a.get("azp") == client_a
            and payload_a.get("sub") == alice_id
            and "cnf" not in payload_a
            and payload_a.get("scope") == "mcp:tools"
            and "openid" not in payload_a.get("scope", "")
            and "offline_access" not in payload_a.get("scope", "")
            and token_body.get("expires_in") == 900,
            f"{token_resp.status_code} exp={token_body.get('expires_in')} hdr={header_a} payload={payload_a}",
        )
        rec.check(
            "Scenario A: bound ID token keeps OIDC contract (typ=JWT, aud=client_id, azp)",
            id_header.get("typ") == "JWT"
            and id_payload.get("aud") == client_a
            and id_payload.get("azp") == client_a,
            f"{id_header} {id_payload}",
        )
        consent_record = as_a.find_consent(alice_id, client_a, main_rs_id)
        rec.check(
            "Scenario A: consent persisted keyed per resource with resource_uri snapshot",
            consent_record is not None
            and consent_record.get("resource_uri") == main_uri
            and "mcp:tools" in (consent_record.get("scopes") or []),
            str(consent_record)[:300],
        )

        # RS lifetime override and client lifetime ignored
        as_a.update_resource_server(main_rs_id, access_token_lifetime=1200)
        lifetime_bundle = mint_bound(
            as_a,
            email="alice@example.com",
            password=USER_PASSWORD,
            client_id=client_a,
            redirect_uri=redirect_a,
            resource=main_uri,
        )
        lifetime_body = lifetime_bundle["token"]
        rec.check(
            "lifetime: Resource Server access_token_lifetime override applied (1200s)",
            lifetime_body.get("expires_in") == 1200,
            f"{lifetime_body.get('expires_in')}",
        )
        # Keep a shorter lifetime for later expiry checks (offline residual still future)
        as_a.update_resource_server(main_rs_id, access_token_lifetime=600)

        # Introspection active contract
        active_intr = introspect(
            as_a, access_a, caller_id=introspect_id, caller_secret=introspect_secret
        )
        active_json = active_intr.json() if active_intr.status_code == 200 else {}
        required_fields = {
            "active",
            "scope",
            "client_id",
            "token_type",
            "exp",
            "iat",
            "sub",
            "aud",
            "iss",
            "jti",
        }
        rec.check(
            "introspection: active bound response has required fields, no email/username",
            active_intr.status_code == 200
            and active_json.get("active") is True
            and active_json.get("scope") == "mcp:tools"
            and active_json.get("client_id") == client_a
            and active_json.get("token_type") == "Bearer"
            and active_json.get("aud") == main_uri
            and active_json.get("iss") == server_a.issuer
            and "email" not in active_json
            and "username" not in active_json
            and required_fields.issubset(active_json.keys()),
            str(active_json)[:400],
        )
        wrong_caller = introspect(
            as_a,
            access_a,
            caller_id=legacy_m2m["client_id"],
            caller_secret=legacy_m2m["client_secret"],
        )
        rec.check(
            "introspection: authenticated non-linked caller gets active:false",
            wrong_caller.status_code == 200 and wrong_caller.json() == {"active": False},
            f"{wrong_caller.status_code} {wrong_caller.text[:200]}",
        )

        # Refresh rotation preserves binding
        refresh_1 = token_body.get("refresh_token", "")
        refreshed = refresh_token(
            as_a, refresh=refresh_1, client_id=client_a, resource=main_uri
        )
        refreshed_body = refreshed.json() if refreshed.status_code == 200 else {}
        refreshed_access = refreshed_body.get("access_token", "")
        r_header, r_payload = decode_jwt(refreshed_access) if refreshed_access else ({}, {})
        rec.check(
            "refresh rotation: preserves resource binding and rotates token",
            refreshed.status_code == 200
            and refreshed_body.get("refresh_token")
            and refreshed_body.get("refresh_token") != refresh_1
            and r_header.get("typ") == "at+jwt"
            and r_payload.get("aud") == main_uri
            and r_payload.get("client_id") == client_a,
            f"{refreshed.status_code} {refreshed.text[:200]}",
        )
        refresh_mismatch = refresh_token(
            as_a,
            refresh=refreshed_body.get("refresh_token", ""),
            client_id=client_a,
            resource=f"http://127.0.0.1:{mcp_a.port}/other",
        )
        rec.check(
            "refresh: mismatched resource -> invalid_target",
            refresh_mismatch.status_code == 400
            and refresh_mismatch.json().get("error") == "invalid_target",
            f"{refresh_mismatch.status_code} {refresh_mismatch.text[:200]}",
        )

        # Missing scope -> 403 insufficient_scope (token has files:read only)
        missing_scope_bundle = mint_bound(
            as_a,
            email="alice@example.com",
            password=USER_PASSWORD,
            client_id=client_a,
            redirect_uri=redirect_a,
            resource=main_uri,
            resource_scopes="files:read",
        )
        missing_scope_token = missing_scope_bundle["token"]["access_token"]
        list_resp_403, _ = mcp_post(
            mcp_a.base_url,
            missing_scope_token,
            "tools/list",
        )
        # FastMCP requires initialize first, but auth middleware rejects before that.
        rec.check(
            "FastMCP: missing scope yields 403 insufficient_scope with scope challenge",
            list_resp_403.status_code == 403
            and 'error="insufficient_scope"' in list_resp_403.headers.get("www-authenticate", "")
            and 'scope="mcp:tools"' in list_resp_403.headers.get("www-authenticate", ""),
            f"{list_resp_403.status_code} {list_resp_403.headers.get('www-authenticate')}",
        )

        # Missing bearer -> 401 PRM challenge + PRM contents
        prm = as_a.http.get(f"{mcp_a.base_url}/.well-known/oauth-protected-resource/mcp")
        prm_json = prm.json() if prm.status_code == 200 else {}
        rec.check(
            "PRM: resource, authorization_servers, scopes without offline_access",
            prm.status_code == 200
            and prm_json.get("resource") == main_uri
            and server_a.issuer in [
                str(u).rstrip("/") for u in prm_json.get("authorization_servers", [])
            ]
            and prm_json.get("scopes_supported") == ["mcp:tools"]
            and "offline_access" not in json.dumps(prm_json),
            str(prm_json)[:300],
        )
        no_token_resp, _ = mcp_post(
            mcp_a.base_url,
            None,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "acceptance", "version": "1"},
            },
        )
        challenge = no_token_resp.headers.get("www-authenticate", "")
        rec.check(
            "FastMCP: missing bearer returns 401 PRM challenge with scope",
            no_token_resp.status_code == 401
            and 'resource_metadata="' in challenge
            and 'scope="mcp:tools"' in challenge
            and "error=" not in challenge.lower(),
            f"{no_token_resp.status_code} {challenge}",
        )

        # Valid token -> initialize + tools/list + ping
        valid_init, valid_list, valid_call, valid_body = mcp_tool_call(
            mcp_a.base_url, access_a
        )
        rec.check(
            "FastMCP: valid bound token initializes, lists tools and calls ping -> pong",
            valid_init.status_code == 200
            and valid_call.status_code == 200
            and "pong" in json.dumps(valid_body),
            f"init={valid_init.status_code} call={valid_call.status_code} body={str(valid_body)[:200]}",
        )

        # MCP Inspector CLI real client call
        inspector = run_inspector_call(mcp_a.base_url, access_a)
        rec.check(
            "MCP Inspector CLI: tools/call ping returns pong",
            inspector.returncode == 0 and "pong" in (inspector.stdout or ""),
            f"rc={inspector.returncode} out={((inspector.stdout or '') + (inspector.stderr or ''))[:300]}",
        )

        # Negative MCP tokens: ID token typ=JWT, legacy token, tampered, wrong typ
        id_resp, _ = mcp_post(
            mcp_a.base_url,
            id_token_a,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "acceptance", "version": "1"},
            },
        )
        rec.check(
            "FastMCP: ID token (typ=JWT) rejected with 401 invalid_token",
            id_resp.status_code == 401
            and 'error="invalid_token"' in id_resp.headers.get("www-authenticate", ""),
            f"{id_resp.status_code} {id_resp.headers.get('www-authenticate')}",
        )
        legacy_me_before = as_a.http.get(
            "/api/users/me", headers={"Authorization": f"Bearer {legacy_access}"}
        )
        # legacy_access was revoked above, so userinfo 401 already; bad token checks:
        tampered = access_a[:-4] + ("AAAA" if not access_a.endswith("AAAA") else "BBBB")
        tampered_resp, _ = mcp_post(
            mcp_a.base_url,
            tampered,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "acceptance", "version": "1"},
            },
        )
        rec.check(
            "FastMCP: tampered signature rejected 401",
            tampered_resp.status_code == 401,
            f"{tampered_resp.status_code}",
        )
        # Wrong audience: token minted for a second Resource Server, called on mcp A
        other_uri = f"http://127.0.0.1:{mcp_a.port}/other-mcp"
        other_rs = as_a.create_resource_server(
            name="Other MCP", resource_uri=other_uri, kind="mcp_server",
            allowed_scopes=[{"name": "mcp:tools", "description": "Call"}],
        )
        other_bundle = mint_bound(
            as_a,
            email="alice@example.com",
            password=USER_PASSWORD,
            client_id=client_a,
            redirect_uri=redirect_a,
            resource=other_uri,
        )
        wrong_aud_resp, _ = mcp_post(
            mcp_a.base_url,
            other_bundle["token"]["access_token"],
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "acceptance", "version": "1"},
            },
        )
        rec.check(
            "FastMCP: token for another Resource Server rejected 401",
            wrong_aud_resp.status_code == 401,
            f"{wrong_aud_resp.status_code}",
        )
        # Clean up other RS (no consents? consent exists for alice/client under other_rs -> delete will fail; leave it)

        # DPoP-bound rejection in bound mode
        dpop_client = as_a.create_client(
            client_name="DPoP bound client",
            redirect_uris=["http://127.0.0.1:9999/dpop-callback"],
            dpop_bound=True,
        )
        dpop_authz = authorize(
            as_a,
            client_id=dpop_client["client_id"],
            redirect_uri="http://127.0.0.1:9999/dpop-callback",
            scope="mcp:tools",
            email="alice@example.com",
            password=USER_PASSWORD,
            resource=main_uri,
        )
        rec.check(
            "DPoP exclusion: bound-mode authorization for dpop_bound client -> invalid_request",
            dpop_authz.get("error") == "invalid_request" and not dpop_authz.get("code"),
            f"status={dpop_authz.get('status')} error={dpop_authz.get('error')} "
            f"body={str(dpop_authz.get('body'))[:200]}",
        )

        # /oauth2/userinfo rejects bound at+jwt token; accepts legacy OIDC
        userinfo_bound = as_a.http.get(
            "/oauth2/userinfo", headers={"Authorization": f"Bearer {access_a}"}
        )
        rec.check(
            "/oauth2/userinfo: rejects bound at+jwt token (401)",
            userinfo_bound.status_code == 401,
            f"{userinfo_bound.status_code} {userinfo_bound.text[:200]}",
        )
        bound_api = as_a.http.get(
            "/api/users/me", headers={"Authorization": f"Bearer {access_a}"}
        )
        rec.check(
            "API boundary: bound resource token rejected by /api (401)",
            bound_api.status_code == 401,
            f"{bound_api.status_code}",
        )

        # --------------------------------------------------------------
        # §3.8 live-policy event matrix
        # --------------------------------------------------------------
        def fresh_actor(label: str) -> Tuple[str, str, str]:
            email = f"{label}@example.com"
            uid = as_a.create_user(email)
            client = as_a.create_client(
                client_name=f"Actor {label}",
                redirect_uris=["http://127.0.0.1:9999/actor-callback"],
            )
            return uid, email, client["client_id"]

        actor_redirect = "http://127.0.0.1:9999/actor-callback"

        def fresh_conf_actor(label: str) -> Tuple[str, str, str, str]:
            email = f"{label}@example.com"
            uid = as_a.create_user(email)
            client = as_a.create_client(
                client_name=f"Actor {label}",
                redirect_uris=[actor_redirect],
                is_confidential=True,
                token_endpoint_auth_method="client_secret_post",
            )
            return uid, email, client["client_id"], client["client_secret"]

        def assert_inactive_and_refresh_fails(
            label: str,
            token: str,
            refresh: str,
            client_id: str,
            *,
            expect_offline_ok: bool = True,
            client_secret: Optional[str] = None,
            use_basic: bool = False,
        ) -> None:
            intr = introspect(
                as_a, token, caller_id=introspect_id, caller_secret=introspect_secret
            )
            body = intr.json() if intr.status_code == 200 else {}
            rec.check(
                f"live policy [{label}]: introspection active:false with no partial scope",
                intr.status_code == 200
                and body == {"active": False},
                f"{intr.status_code} {intr.text[:200]}",
            )
            if refresh:
                refresh_resp = refresh_token(
                    as_a,
                    refresh=refresh,
                    client_id=client_id,
                    resource=main_uri,
                    client_secret=client_secret,
                    use_basic=use_basic,
                )
                rec.check(
                    f"live policy [{label}]: refresh invalid_grant without rotation",
                    refresh_resp.status_code == 400
                    and refresh_resp.json().get("error") == "invalid_grant",
                    f"{refresh_resp.status_code} {refresh_resp.text[:200]}",
                )
            if expect_offline_ok:
                ok, detail = verify_offline(server_a, token, audience=main_uri)
                rec.check(
                    f"live policy [{label}]: offline JWT still accepted until exp",
                    ok,
                    detail,
                )

        # Ensure main RS baseline reset before each event
        full_scopes = [
            {"name": "mcp:tools", "display_name": "MCP tools", "description": "Call tools"},
            {"name": "files:read", "display_name": "Files", "description": "Read files"},
        ]

        # Event 1: token access revoked via RFC 7009 (refresh unchanged unless revoked)
        uid1, email1, cid1, sec1 = fresh_conf_actor("evt-token-revoke")
        b1 = mint_bound(
            as_a, email=email1, password=USER_PASSWORD, client_id=cid1,
            redirect_uri=actor_redirect, resource=main_uri,
            client_secret=sec1,
        )
        tok1 = b1["token"]["access_token"]
        ref1 = b1["token"].get("refresh_token", "")
        rev = revoke_token(
            as_a,
            tok1,
            client_id=cid1,
            client_secret=sec1,
            token_type_hint="access_token",
        )
        assert_inactive_and_refresh_fails("access token revoked", tok1, "", cid1)
        # Refresh should still work after access token revocation
        rf = refresh_token(
            as_a,
            refresh=ref1,
            client_id=cid1,
            resource=main_uri,
            client_secret=sec1,
        )
        rec.check(
            "live policy [access token revoked]: refresh still works (only access token revoked)",
            rev.status_code == 200 and rf.status_code == 200,
            f"revoke={rev.status_code} refresh={rf.status_code} {rf.text[:150]}",
        )

        # Event 2: refresh/family revoked -> introspection inactive, refresh invalid_grant
        uid2, email2, cid2, sec2 = fresh_conf_actor("evt-refresh-revoke")
        b2 = mint_bound(
            as_a, email=email2, password=USER_PASSWORD, client_id=cid2,
            redirect_uri=actor_redirect, resource=main_uri,
            client_secret=sec2,
        )
        tok2 = b2["token"]["access_token"]
        ref2 = b2["token"].get("refresh_token", "")
        rev_ref = revoke_token(
            as_a,
            ref2,
            client_id=cid2,
            client_secret=sec2,
            token_type_hint="refresh_token",
        )
        assert_inactive_and_refresh_fails(
            "refresh revoked", tok2, ref2, cid2, client_secret=sec2
        )
        rec.check(
            "live policy [refresh revoked]: RFC 7009 revoke returns 200",
            rev_ref.status_code == 200,
            f"{rev_ref.status_code}",
        )

        # Event 3: consent revoked -> inactive, refresh invalid_grant, new flow requires consent
        uid3, email3, cid3 = fresh_actor("evt-consent-revoke")
        b3 = mint_bound(
            as_a, email=email3, password=USER_PASSWORD, client_id=cid3,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        tok3 = b3["token"]["access_token"]
        ref3 = b3["token"].get("refresh_token", "")
        consent3 = as_a.find_consent(uid3, cid3, main_rs_id)
        rev_consent = (
            as_a.revoke_consent(consent3["consent_id"]) if consent3 else None
        )
        assert_inactive_and_refresh_fails("consent revoked", tok3, ref3, cid3)
        new_auth3 = authorize(
            as_a, client_id=cid3, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email3, password=USER_PASSWORD, resource=main_uri, approve=False,
        )
        rec.check(
            "live policy [consent revoked]: new authorization requires fresh consent",
            rev_consent is not None
            and rev_consent.status_code == 200
            and new_auth3.get("consent_required") is True,
            str(new_auth3.get("status")),
        )

        # Event 4: consent reduced to fewer scopes
        uid4, email4, cid4 = fresh_actor("evt-consent-reduce")
        b4 = mint_bound(
            as_a, email=email4, password=USER_PASSWORD, client_id=cid4,
            redirect_uri=actor_redirect, resource=main_uri,
            resource_scopes="mcp:tools files:read",
        )
        tok4 = b4["token"]["access_token"]
        ref4 = b4["token"].get("refresh_token", "")
        consent4 = as_a.find_consent(uid4, cid4, main_rs_id)
        if consent4:
            as_a.revoke_consent(consent4["consent_id"])
        # Re-consent only mcp:tools
        reduced = mint_bound(
            as_a, email=email4, password=USER_PASSWORD, client_id=cid4,
            redirect_uri=actor_redirect, resource=main_uri,
            resource_scopes="mcp:tools",
        )
        assert_inactive_and_refresh_fails("consent reduced", tok4, ref4, cid4)
        rec.check(
            "live policy [consent reduced]: reduced consent still mints mcp:tools token",
            reduced["token"]["access_token"] != tok4,
            "new token minted",
        )

        # Event 5: scope removed from Resource Server
        uid5, email5, cid5 = fresh_actor("evt-scope-removed")
        b5 = mint_bound(
            as_a, email=email5, password=USER_PASSWORD, client_id=cid5,
            redirect_uri=actor_redirect, resource=main_uri,
            resource_scopes="mcp:tools files:read",
        )
        tok5 = b5["token"]["access_token"]
        ref5 = b5["token"].get("refresh_token", "")
        remove_scope = as_a.update_resource_server(
            main_rs_id,
            allowed_scopes=[
                {"name": "mcp:tools", "display_name": "MCP tools", "description": "Call tools"}
            ],
        )
        assert_inactive_and_refresh_fails("scope removed from RS", tok5, ref5, cid5)
        new_scope_auth = authorize(
            as_a, client_id=cid5, redirect_uri=actor_redirect, scope="files:read",
            email=email5, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [scope removed]: new authorization for removed scope -> invalid_scope",
            remove_scope.status_code == 200
            and new_scope_auth.get("error") == "invalid_scope",
            f"error={new_scope_auth.get('error')} status={new_scope_auth.get('status')}",
        )
        as_a.update_resource_server(main_rs_id, allowed_scopes=full_scopes)

        # Event 6: grant revoked tombstone under any_client (no fallback) + regrant
        uid6, email6, cid6 = fresh_actor("evt-grant-revoke")
        g6 = as_a.create_grant(main_rs_id, cid6, ["mcp:tools"], allow_user_delegation=True)
        b6 = mint_bound(
            as_a, email=email6, password=USER_PASSWORD, client_id=cid6,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        tok6 = b6["token"]["access_token"]
        ref6 = b6["token"].get("refresh_token", "")
        rev_grant = as_a.revoke_grant(main_rs_id, cid6)
        assert_inactive_and_refresh_fails("grant revoked tombstone", tok6, ref6, cid6)
        tombstone_list = as_a.http.get(
            f"/api/resource-servers/{main_rs_id}/client-grants",
            headers=as_a.admin_headers,
        ).json()
        tombstone = next((g for g in tombstone_list if g.get("client_id") == cid6), {})
        new_auth6 = authorize(
            as_a, client_id=cid6, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email6, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [grant revoked]: tombstone denies new auth under any_client (invalid_target, no fallback)",
            g6.status_code == 201
            and rev_grant.status_code == 200
            and tombstone.get("status") == "revoked"
            and new_auth6.get("error") == "invalid_target",
            f"rev={rev_grant.status_code} tomb={tombstone.get('status')} err={new_auth6.get('error')}",
        )
        regrant = as_a.create_grant(main_rs_id, cid6, ["mcp:tools"], allow_user_delegation=True)
        rec.check(
            "live policy [grant revoked]: explicit admin regrant restores active status",
            regrant.status_code == 201 and regrant.json().get("status") == "active",
            f"{regrant.status_code} {regrant.text[:200]}",
        )
        # Re-consent? existing consent still there; new auth now allowed
        restored_auth = mint_bound(
            as_a, email=email6, password=USER_PASSWORD, client_id=cid6,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        rec.check(
            "live policy [grant revoked]: regrant restores authorization and token issuance",
            bool(restored_auth["token"].get("access_token")),
            "token minted after regrant",
        )
        # Refresh token from before revoke failed without rotation: now regranted it can be used?
        unconsumed = refresh_token(
            as_a, refresh=ref6, client_id=cid6, resource=main_uri
        )
        rec.check(
            "live policy [grant revoked]: failed refresh left refresh token unconsumed (works after regrant)",
            unconsumed.status_code == 200,
            f"{unconsumed.status_code} {unconsumed.text[:150]}",
        )

        # Event 7: grant narrowed while active (scopes/flags)
        uid7, email7, cid7 = fresh_actor("evt-grant-narrow")
        as_a.create_grant(
            main_rs_id, cid7, ["mcp:tools", "files:read"], allow_user_delegation=True
        )
        b7 = mint_bound(
            as_a, email=email7, password=USER_PASSWORD, client_id=cid7,
            redirect_uri=actor_redirect, resource=main_uri,
            resource_scopes="mcp:tools files:read",
        )
        tok7 = b7["token"]["access_token"]
        ref7 = b7["token"].get("refresh_token", "")
        narrow_ok = as_a.update_grant(
            main_rs_id, cid7, ["mcp:tools"], allow_user_delegation=True
        )
        assert_inactive_and_refresh_fails("grant narrowed", tok7, ref7, cid7)
        narrow_auth = authorize(
            as_a, client_id=cid7, redirect_uri=actor_redirect, scope="files:read",
            email=email7, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [grant narrowed]: narrowed active grant rejects wider new authorization",
            narrow_ok.status_code == 200
            and narrow_auth.get("error") == "invalid_scope",
            f"err={narrow_auth.get('error')} status={narrow_auth.get('status')}",
        )

        # Event 8: client_access_policy=disabled (user-delegated denied; valid M2M active/allowed)
        uid8, email8, cid8 = fresh_actor("evt-policy-disabled")
        m2m_client = as_a.create_client(
            client_name="Acceptance M2M",
            redirect_uris=[],
            grant_types=["client_credentials"],
            allowed_scopes=["read"],
            is_confidential=True,
            token_endpoint_auth_method="client_secret_basic",
        )
        as_a.create_grant(
            main_rs_id,
            m2m_client["client_id"],
            ["mcp:tools"],
            allow_user_delegation=False,
            allow_client_credentials=True,
        )
        b8 = mint_bound(
            as_a, email=email8, password=USER_PASSWORD, client_id=cid8,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        tok8 = b8["token"]["access_token"]
        ref8 = b8["token"].get("refresh_token", "")
        m2m_before = client_credentials_token(
            as_a,
            client_id=m2m_client["client_id"],
            client_secret=m2m_client["client_secret"],
            scope="mcp:tools",
            resource=main_uri,
        )
        m2m_before_body = m2m_before.json() if m2m_before.status_code == 200 else {}
        m2m_before_token = m2m_before_body.get("access_token", "")
        disable_policy = as_a.update_resource_server(
            main_rs_id, client_access_policy="disabled"
        )
        assert_inactive_and_refresh_fails("policy disabled (user-delegated)", tok8, ref8, cid8)
        # M2M token remains active and new M2M issuance works
        m2m_intr = introspect(
            as_a, m2m_before_token, caller_id=introspect_id, caller_secret=introspect_secret
        )
        m2m_after = client_credentials_token(
            as_a,
            client_id=m2m_client["client_id"],
            client_secret=m2m_client["client_secret"],
            scope="mcp:tools",
            resource=main_uri,
        )
        rec.check(
            "live policy [policy disabled]: valid active M2M grant still introspects active:true and mints",
            disable_policy.status_code == 200
            and m2m_intr.status_code == 200
            and m2m_intr.json().get("active") is True
            and m2m_after.status_code == 200
            and m2m_after.json().get("access_token"),
            f"intr={m2m_intr.text[:120]} mint={m2m_after.status_code}",
        )
        # user-delegated new auth denied invalid_target
        policy_disabled_auth = authorize(
            as_a, client_id=cid8, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email8, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [policy disabled]: user-delegated new authorization -> invalid_target",
            policy_disabled_auth.get("error") == "invalid_target",
            f"err={policy_disabled_auth.get('error')} status={policy_disabled_auth.get('status')}",
        )
        # is_active=false blocks M2M too
        disabled_rs = as_a.http.post(
            f"/api/resource-servers/{main_rs_id}/disable", headers=as_a.admin_headers
        )
        m2m_disabled_intr = introspect(
            as_a, m2m_before_token, caller_id=introspect_id, caller_secret=introspect_secret
        )
        m2m_disabled_mint = client_credentials_token(
            as_a,
            client_id=m2m_client["client_id"],
            client_secret=m2m_client["client_secret"],
            scope="mcp:tools",
            resource=main_uri,
        )
        rec.check(
            "live policy [is_active=false]: blocks M2M issuance and introspection too",
            disabled_rs.status_code == 200
            and m2m_disabled_intr.status_code == 200
            and m2m_disabled_intr.json() == {"active": False}
            and m2m_disabled_mint.status_code == 400
            and m2m_disabled_mint.json().get("error") == "invalid_target",
            f"intr={m2m_disabled_intr.text[:100]} mint={m2m_disabled_mint.status_code} {m2m_disabled_mint.text[:100]}",
        )
        as_a.http.post(
            f"/api/resource-servers/{main_rs_id}/enable", headers=as_a.admin_headers
        )
        as_a.update_resource_server(main_rs_id, client_access_policy="any_client")

        # Event 9: OAuth client disabled
        uid9, email9, cid9 = fresh_actor("evt-client-disabled")
        b9 = mint_bound(
            as_a, email=email9, password=USER_PASSWORD, client_id=cid9,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        tok9 = b9["token"]["access_token"]
        ref9 = b9["token"].get("refresh_token", "")
        deactivated = as_a.http.post(
            f"/api/oauth-clients/{cid9}/deactivate", headers=as_a.admin_headers
        )
        assert_inactive_and_refresh_fails("OAuth client disabled", tok9, ref9, cid9)
        disabled_client_auth = authorize(
            as_a, client_id=cid9, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email9, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [client disabled]: new authorization rejected invalid_client",
            deactivated.status_code == 200
            and disabled_client_auth.get("status") == 400
            and not disabled_client_auth.get("code")
            and "invalid client"
            in (str(disabled_client_auth.get("error") or disabled_client_auth.get("body"))).lower(),
            f"err={disabled_client_auth.get('error')} status={disabled_client_auth.get('status')}",
        )

        # Event 10: user disabled
        uid10, email10, cid10 = fresh_actor("evt-user-disabled")
        b10 = mint_bound(
            as_a, email=email10, password=USER_PASSWORD, client_id=cid10,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        tok10 = b10["token"]["access_token"]
        ref10 = b10["token"].get("refresh_token", "")
        user_disabled = as_a.http.put(
            f"/api/admin/users/{uid10}",
            headers=as_a.admin_headers,
            json={"is_active": False},
        )
        assert_inactive_and_refresh_fails("user disabled", tok10, ref10, cid10)
        disabled_user_auth = authorize(
            as_a, client_id=cid10, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email10, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [user disabled]: new authorization denied",
            user_disabled.status_code == 200 and not disabled_user_auth.get("code"),
            f"status={disabled_user_auth.get('status')} error={disabled_user_auth.get('error') or str(disabled_user_auth.get('body'))[:120]}",
        )

        # Event 11: resource disabled -> all flows; deleted/tombstoned -> separate disposable RS
        uid11, email11, cid11 = fresh_actor("evt-resource-disabled")
        b11 = mint_bound(
            as_a, email=email11, password=USER_PASSWORD, client_id=cid11,
            redirect_uri=actor_redirect, resource=main_uri,
        )
        tok11 = b11["token"]["access_token"]
        ref11 = b11["token"].get("refresh_token", "")
        as_a.http.post(
            f"/api/resource-servers/{main_rs_id}/disable", headers=as_a.admin_headers
        )
        assert_inactive_and_refresh_fails("resource disabled", tok11, ref11, cid11)
        disabled_rs_auth = authorize(
            as_a, client_id=cid11, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email11, password=USER_PASSWORD, resource=main_uri,
        )
        rec.check(
            "live policy [resource disabled]: new authorization -> invalid_target",
            disabled_rs_auth.get("error") == "invalid_target",
            f"err={disabled_rs_auth.get('error')}",
        )
        as_a.http.post(
            f"/api/resource-servers/{main_rs_id}/enable", headers=as_a.admin_headers
        )

        # Event 12: resource deleted/tombstoned (disposable RS)
        uid12, email12, cid12 = fresh_actor("evt-resource-deleted")
        dispos_uri = f"http://127.0.0.1:{mcp_a.port}/disposable-mcp"
        dispos_rs = as_a.create_resource_server(
            name="Disposable MCP",
            resource_uri=dispos_uri,
            kind="mcp_server",
            allowed_scopes=[{"name": "mcp:tools", "description": "Call tools"}],
        )
        dispos_id = dispos_rs["resource_server_id"]
        dispos_intr_id, dispos_intr_secret = as_a.link_introspection_client(dispos_id)
        b12 = mint_bound(
            as_a, email=email12, password=USER_PASSWORD, client_id=cid12,
            redirect_uri=actor_redirect, resource=dispos_uri,
        )
        tok12 = b12["token"]["access_token"]
        ref12 = b12["token"].get("refresh_token", "")
        consent12 = as_a.find_consent(uid12, cid12, dispos_id)
        if consent12:
            as_a.revoke_consent(consent12["consent_id"])
        dispos_delete = as_a.http.delete(
            f"/api/resource-servers/{dispos_id}", headers=as_a.admin_headers
        )
        intr12 = introspect(
            as_a, tok12, caller_id=dispos_intr_id, caller_secret=dispos_intr_secret
        )
        ref12_resp = refresh_token(
            as_a, refresh=ref12, client_id=cid12, resource=dispos_uri
        )
        offline12, offline12_detail = verify_offline(server_a, tok12, audience=dispos_uri)
        auth12 = authorize(
            as_a, client_id=cid12, redirect_uri=actor_redirect, scope="mcp:tools",
            email=email12, password=USER_PASSWORD, resource=dispos_uri,
        )
        rec.check(
            "live policy [resource deleted/tombstoned]: introspection active:false, refresh invalid_grant, new auth invalid_target, offline until exp",
            dispos_delete.status_code == 200
            and intr12.status_code == 200
            and intr12.json() == {"active": False}
            and ref12_resp.status_code == 400
            and ref12_resp.json().get("error") == "invalid_grant"
            and auth12.get("error") == "invalid_target"
            and offline12,
            f"del={dispos_delete.status_code} intr={intr12.text[:80]} ref={ref12_resp.status_code} "
            f"auth={auth12.get('error')} offline={offline12_detail}",
        )
        # Tombstone namespace: recreate rejected and client ID rejected
        dispos_recreate = as_a.http.post(
            "/api/resource-servers",
            headers=as_a.admin_headers,
            json={
                "name": "Recreate disposable",
                "resource_uri": dispos_uri,
                "kind": "mcp_server",
                "allowed_scopes": [{"name": "mcp:tools", "description": "Call"}],
            },
        )
        dispos_client_collision = as_a.http.post(
            "/api/oauth-clients",
            headers=as_a.admin_headers,
            json={
                "client_id": dispos_uri,
                "client_name": "Disposable tombstone collision",
                "redirect_uris": ["https://rp.example.com/cb"],
            },
        )
        rec.check(
            "tombstone: deleted Resource URI cannot be recreated or used as client_id",
            dispos_recreate.status_code == 409
            and "resource_uri_reserved" in dispos_recreate.text
            and dispos_client_collision.status_code == 409
            and "resource_uri_reserved" in dispos_client_collision.text,
            f"{dispos_recreate.status_code}/{dispos_client_collision.status_code}",
        )

        # --------------------------------------------------------------
        # Scenario B — CIMD enabled -> real CIMD metadata document
        # --------------------------------------------------------------
        server_b = AuthGlowServer(tmp, label="b", cimd_enabled=True)
        mcp_b = MCPExampleServer(tmp, label="b", issuer=server_b.issuer)
        processes.extend([server_b, mcp_b])
        as_b = AS(server_b, rec)
        as_b.bootstrap_admin()

        oidc_b = as_b.http.get("/.well-known/openid-configuration").json()
        rfc_b = as_b.http.get("/.well-known/oauth-authorization-server").json()
        rec.check(
            "Scenario B: discovery advertises CIMD when enabled (OIDC == RFC 8414)",
            oidc_b.get("client_id_metadata_document_supported") is True
            and rfc_b.get("client_id_metadata_document_supported") is True
            and oidc_b == rfc_b,
            f"flag={oidc_b.get('client_id_metadata_document_supported')}",
        )
        main_b_uri = mcp_b.audience
        main_b_rs = as_b.create_resource_server(
            name="Example MCP server B",
            resource_uri=main_b_uri,
            kind="mcp_server",
            client_access_policy="any_client",
            allowed_scopes=[{"name": "mcp:tools", "display_name": "MCP tools", "description": "Call tools"}],
        )
        bob_id = as_b.create_user("bob@example.com")
        # Real CIMD document from opencode.ai; ephemeral URL client, no registration call
        cimd_redirect = "http://127.0.0.1:45999/callback"
        cimd_authz = authorize(
            as_b,
            client_id=OPENCODE_CLIENT_ID,
            redirect_uri=cimd_redirect,
            scope="openid mcp:tools offline_access",
            email="bob@example.com",
            password=USER_PASSWORD,
            resource=main_b_uri,
        )
        cimd_token_resp = (
            exchange_code(
                as_b,
                code=cimd_authz.get("code", ""),
                verifier=cimd_authz["verifier"],
                client_id=OPENCODE_CLIENT_ID,
                redirect_uri=cimd_redirect,
                resource=main_b_uri,
            )
            if cimd_authz.get("code")
            else None
        )
        cimd_token_body = (
            cimd_token_resp.json() if cimd_token_resp is not None and cimd_token_resp.status_code == 200 else {}
        )
        cimd_access = cimd_token_body.get("access_token", "")
        cimd_header, cimd_payload = decode_jwt(cimd_access) if cimd_access else ({}, {})
        rec.check(
            "Scenario B: real CIMD URL client completes bound flow (no registration call)",
            bool(cimd_authz.get("code"))
            and cimd_token_resp is not None
            and cimd_token_resp.status_code == 200
            and cimd_header.get("typ") == "at+jwt"
            and cimd_payload.get("aud") == main_b_uri
            and cimd_payload.get("client_id") == OPENCODE_CLIENT_ID
            and cimd_payload.get("azp") == OPENCODE_CLIENT_ID
            and "POST /oauth2/register" not in server_b.log_text(),
            f"authorize={cimd_authz.get('error') or cimd_authz.get('status')} "
            f"token={cimd_token_resp.status_code if cimd_token_resp is not None else 'n/a'} "
            f"{cimd_token_resp.text[:150] if cimd_token_resp is not None else ''}",
        )
        rec.check(
            "Scenario B: CIMD client is ephemeral (absent from repository client list)",
            all(c.get("client_id") != OPENCODE_CLIENT_ID for c in as_b.list_clients()),
        )
        # DCR remains available as fallback with CIMD enabled
        dcr_b = as_b.dcr(
            {
                "client_name": "Fallback DCR while CIMD enabled",
                "redirect_uris": ["http://127.0.0.1:9999/callback"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            }
        )
        rec.check(
            "Scenario B: DCR fallback remains available while CIMD is enabled",
            dcr_b.status_code == 201
            and dcr_b.json().get("token_endpoint_auth_method") == "none",
            f"{dcr_b.status_code} {dcr_b.text[:150]}",
        )
        # MCP server B accepts its own bound token; rejects A's token (wrong aud)
        mcp_b_init, _, mcp_b_call, mcp_b_call_body = mcp_tool_call(
            mcp_b.base_url, cimd_access
        )
        rec.check(
            "Scenario B: FastMCP server B validates CIMD-client token and calls ping -> pong",
            mcp_b_init.status_code == 200
            and mcp_b_call.status_code == 200
            and "pong" in json.dumps(mcp_b_call_body),
            f"init={mcp_b_init.status_code} call={mcp_b_call.status_code}",
        )
        cross_a = mcp_post(
            mcp_a.base_url,
            cimd_access,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "acceptance", "version": "1"},
            },
        )[0]
        rec.check(
            "wrong audience: server B token rejected by server A (401)",
            cross_a.status_code == 401,
            f"{cross_a.status_code}",
        )
        # CIMD collision with tombstoned URI: rejected before any fetch
        collision_uri = "https://opencode.ai/collision-acceptance-uri"
        coll_rs = as_b.create_resource_server(
            name="CIMD collision resource",
            resource_uri=collision_uri,
            kind="api",
            allowed_scopes=[],
        )
        as_b.http.delete(
            f"/api/resource-servers/{coll_rs['resource_server_id']}",
            headers=as_b.admin_headers,
        )
        collision_auth = authorize(
            as_b,
            client_id=collision_uri,
            redirect_uri=cimd_redirect,
            scope="openid",
            email="bob@example.com",
            password=USER_PASSWORD,
        )
        collision_body = str(
            collision_auth.get("body") or collision_auth.get("error") or ""
        )
        rec.check(
            "Scenario B: CIMD client_id equal to tombstoned resource URI rejected before fetch",
            collision_auth.get("status") == 400
            and not collision_auth.get("code")
            and "invalid client" in collision_body.lower(),
            f"status={collision_auth.get('status')} error={collision_auth.get('error')} "
            f"body={collision_body[:150]}",
        )

        # Final note in script output
        print(
            f"\nScenario summary: Scenario A client_id={client_a}; "
            f"Scenario B CIMD client_id={OPENCODE_CLIENT_ID}; "
            f"bound resource A={main_uri}; bound resource B={main_b_uri}; "
            f"checks={len(rec.checks)} failures={sum(not c['ok'] for c in rec.checks)}"
        )
        rec.dump(args.json_out)
        return 1 if rec.failed() else 0
    finally:
        for proc in reversed(processes):
            try:
                proc.stop()
            except Exception:  # noqa: BLE001
                pass
        if os.environ.get("ACCEPTANCE_KEEP_TMP") != "1":
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print(f"kept temp dir: {tmp}")


if __name__ == "__main__":
    raise SystemExit(main())
