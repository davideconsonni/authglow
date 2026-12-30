"""Tiny client for the local OIDF conformance suite (dev mode, no API token)."""
import json
import socket
import ssl
import sys
import urllib.parse
import urllib.request

HOST = "localhost.emobix.co.uk"
PORT = 8443
BASE = f"https://{HOST}:{PORT}"

_orig_getaddrinfo = socket.getaddrinfo


def _patched_getaddrinfo(host, port, *args, **kwargs):
    if host == HOST:
        host = "127.0.0.1"
    return _orig_getaddrinfo(host, port, *args, **kwargs)


socket.getaddrinfo = _patched_getaddrinfo

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE


def api(method, path, params=None, body=None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=120) as resp:
            raw = resp.read()
            if not raw:
                return resp.status, None
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


if __name__ == "__main__":
    d = sys.argv[1]
    clients = json.load(open(d + "/clients.json", encoding="utf-8"))
    c1, c2, c3 = clients
    config = {
        "alias": "authglow-basic",
        "description": "AuthGlow 1.0.0 Basic OP local podman run",
        "server": {
            "discoveryUrl": "http://authglow:8080/.well-known/openid-configuration"
        },
        "client": {
            "client_id": c1["client_id"],
            "client_secret": c1["client_secret"],
        },
        "client2": {
            "client_id": c2["client_id"],
            "client_secret": c2["client_secret"],
        },
        "client_secret_post": {
            "client_id": c3["client_id"],
            "client_secret": c3["client_secret"],
        },
    }
    variant = {"server_metadata": "discovery", "client_registration": "static_client"}
    status, out = api(
        "POST",
        "/api/plan",
        params={
            "planName": "oidcc-basic-certification-test-plan",
            "variant": json.dumps(variant),
        },
        body=config,
    )
    print("create plan:", status)
    print(json.dumps(out, indent=1)[:1500])
    plan_id = out.get("id") if isinstance(out, dict) else None
    if plan_id:
        open(d + "/plan_id.txt", "w").write(plan_id)
        status, plan = api("GET", "/api/plan/" + plan_id)
        print("get plan:", status)
        json.dump(plan, open(d + "/plan.json", "w", encoding="utf-8"), indent=1)
        print("modules:", len(plan.get("modules", [])))
        print("config:", json.dumps(plan.get("config"), indent=1)[:900])
        for k in ("configErrors", "validationResult", "error", "result"):
            if k in plan:
                print(k, json.dumps(plan[k])[:800])
