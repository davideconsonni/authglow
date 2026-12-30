"""Register the 3 static AuthGlow conformance clients via DCR and create the OIDF plan.

Usage: python setup_plan.py <workdir>
Writes <workdir>/clients.json and <workdir>/plan_id.txt.
Requires the stack from compose.yml to be up (authglow on 127.0.0.1:8080,
suite on https://localhost.emobix.co.uk:8443).
"""
import json
import os
import sys
import urllib.request

from suite import api

ALIAS = "authglow-basic"
REDIRECT_URI = f"https://localhost.emobix.co.uk:8443/test/a/{ALIAS}/callback"
AUTHGLOW = "http://127.0.0.1:8080"


def register(name, method):
    body = {
        "redirect_uris": [REDIRECT_URI],
        "client_name": name,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": method,
        "scope": "openid profile email address phone offline_access",
    }
    req = urllib.request.Request(
        AUTHGLOW + "/oauth2/register",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def main():
    d = sys.argv[1]
    clients = [
        register("OIDF conformance basic 1", "client_secret_basic"),
        register("OIDF conformance basic 2", "client_secret_basic"),
        register("OIDF conformance basic post", "client_secret_post"),
    ]
    json.dump(clients, open(os.path.join(d, "clients.json"), "w", encoding="utf-8"), indent=1)
    c1, c2, c3 = clients
    config = {
        "alias": ALIAS,
        "description": "AuthGlow 1.0.0 Basic OP local podman run",
        "server": {"discoveryUrl": "http://authglow:8080/.well-known/openid-configuration"},
        "client": {"client_id": c1["client_id"], "client_secret": c1["client_secret"]},
        "client2": {"client_id": c2["client_id"], "client_secret": c2["client_secret"]},
        "client_secret_post": {
            "client_id": c3["client_id"],
            "client_secret": c3["client_secret"],
        },
    }
    variant = {"server_metadata": "discovery", "client_registration": "static_client"}
    status, out = api(
        "POST",
        "/api/plan",
        params={"planName": "oidcc-basic-certification-test-plan", "variant": json.dumps(variant)},
        body=config,
    )
    print("create plan:", status, out.get("id") if isinstance(out, dict) else str(out)[:200])
    if status != 201 or not isinstance(out, dict):
        raise SystemExit(1)
    open(os.path.join(d, "plan_id.txt"), "w").write(out["id"])
    print("clients:", [c["client_id"] for c in clients])


if __name__ == "__main__":
    main()
