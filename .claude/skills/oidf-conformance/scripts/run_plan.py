"""Run every module of the OIDF Basic OP plan against AuthGlow.

Drives browser interactions with visit.js (Playwright) and records a compact
JSON + Markdown report. Usage:
    python run_plan.py <workdir> [module ...]
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

from suite import api

d = sys.argv[1]
only = sys.argv[2:]
plan_id = open(os.path.join(d, "plan_id.txt")).read().strip()
state_file = os.path.join(d, "state.json")
meta = json.load(urllib.request.urlopen("http://127.0.0.1:8080/api/meta", timeout=10))
email = meta["demo_user_email"]
password = meta["demo_user_password"]

s, plan = api("GET", "/api/plan/" + plan_id)
if s != 200:
    print("cannot load plan", s, plan)
    sys.exit(1)
modules = plan["modules"]
if only:
    modules = [m for m in modules if m["testModule"] in only]
if not modules:
    print("no modules matched")
    sys.exit(1)

# Delete stale runners waiting from earlier experiments.
stale_file = os.path.join(d, "last_runner_id.txt")
if os.path.exists(stale_file):
    try:
        api("DELETE", "/api/runner/" + open(stale_file).read().strip())
    except Exception:
        pass
for m in modules:
    for inst in m.get("instances") or []:
        try:
            api("DELETE", "/api/runner/" + inst)
        except Exception:
            pass
time.sleep(1.0)

results_path = os.path.join(d, "results.json")
results = {}
if os.path.exists(results_path):
    try:
        results = {r["testModule"]: r for r in json.load(open(results_path, encoding="utf-8"))}
    except Exception:
        results = {}

visited_culler = ["oidcc-prompt-none-not-logged-in"]


def summarize_log(log):
    fails = []
    warns = []
    for e in log or []:
        res = e.get("result")
        msg = str(e.get("msg") or e.get("error") or "")
        if res in ("FAILURE", "FAILED"):
            fails.append(msg[:300])
        elif res == "WARNING":
            warns.append(msg[:200])
    return fails, warns


def visit(url, module_name, clear=False):
    args = [
        "node",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "visit.js"),
        url,
        email,
        password,
        state_file,
    ]
    if clear:
        args.append("--clear")
    if "prompt=none" in url:
        args.append("--no-login")
    env = dict(os.environ)
    env["VISIT_TIMEOUT_MS"] = "8000" if "prompt=none" in url else "25000"
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=60, env=env)
        out = p.stdout.strip()
        idx = out.find("{")
        return json.loads(out[idx:]) if idx >= 0 else {"raw": out[-500:], "stderr": p.stderr[-500:]}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def run_module(m):
    name = m["testModule"]
    variant = m.get("variant") or {}
    s, created = api(
        "POST",
        "/api/runner",
        params={"test": name, "plan": plan_id, "variant": json.dumps(variant)},
    )
    if s not in (200, 201) or not created or "id" not in created:
        return {"runnerId": rid, "testModule": name, "status": "ERROR", "result": None, "detail": f"create failed {s} {created}"}
    rid = created["id"]
    started = False
    visited = set()
    visits = []
    timed_out = False
    timeout = 150 if name == "oidcc-codereuse-30seconds" else 75
    deadline = time.time() + timeout
    clear_pending = name in visited_culler
    final_info = {}
    last_state = ""
    review_candidate_since = None

    while time.time() < deadline:
        s, info = api("GET", "/api/info/" + rid)
        if s != 200 or not isinstance(info, dict):
            break
        st = info.get("status")
        if st != last_state:
            print(f"  [{name}] state {last_state} -> {st} result={info.get('result')}", flush=True)
        last_state = st
        if st == "CONFIGURED" and not started:
            sst, sout = api("POST", "/api/runner/" + rid)
            print(f"  [{name}] started -> {sst} {str(sout)[:120]}", flush=True)
            started = True
        if st in ("FINISHED", "INTERRUPTED"):
            final_info = info
            break
        urls = []
        if st != "CREATED":
            sb, b = api("GET", "/api/runner/browser/" + rid)
            urls = ((b or {}).get("urls") if isinstance(b, dict) else None) or []
            for u in urls:
                if u in visited:
                    continue
                visited.add(u)
                v = visit(u, name, clear=clear_pending)
                if clear_pending:
                    clear_pending = False
                visits.append({"url": u[:300], "action": v.get("action"), "callback": (v.get("callbackUrl") or "")[:300], "page": (v.get("pageInfo") or {}).get("text", "")[:200], "errors": (v.get("errors") or [])[:4]})
                try:
                    api("POST", "/api/runner/browser/" + rid + "/visit", params={"url": u})
                except Exception:
                    pass
        # Tests that end with a REVIEW placeholder (screenshot upload) park in
        # WAITING with no pending browser URL after all checks succeeded.
        if st == "WAITING" and visited and not [u for u in urls if u not in visited]:
            if review_candidate_since is None:
                review_candidate_since = time.time()
            elif time.time() - review_candidate_since > 4:
                slog = api("GET", "/api/log/" + rid)[1]
                if isinstance(slog, list) and any(e.get("result") == "REVIEW" for e in slog) and not any(e.get("result") in ("FAILURE", "FAILED") for e in slog):
                    reviews = [str(e.get("msg") or "")[:160] for e in slog if e.get("result") == "REVIEW"]
                    api("DELETE", "/api/runner/" + rid)
                    print(f"  [{name}] REVIEW placeholder reached: {reviews[:2]}", flush=True)
                    rec = {"runnerId": rid, "testModule": name, "status": "FINISHED_REVIEW", "result": "REVIEW", "timedOut": False, "visits": visits, "failures": [], "warnings": [], "review": reviews[:4]}
                    print(json.dumps({k: rec[k] for k in ("testModule", "status", "result", "timedOut")}), flush=True)
                    return rec
                review_candidate_since = time.time()
        else:
            review_candidate_since = None
        time.sleep(0.6)
    else:
        timed_out = True

    s, log = api("GET", "/api/log/" + rid)
    if timed_out:
        final_info = api("GET", "/api/info/" + rid)[1] or {}
        api("DELETE", "/api/runner/" + rid)
        time.sleep(0.5)
        final_info = api("GET", "/api/info/" + rid)[1] or final_info

    fails, warns = summarize_log(log if isinstance(log, list) else [])
    rec = {
        "runnerId": rid, "testModule": name,
        "status": final_info.get("status") or last_state,
        "result": final_info.get("result"),
        "timedOut": timed_out,
        "visits": visits,
        "failures": fails[:12],
        "warnings": warns[:8],
    }
    print(json.dumps({k: rec[k] for k in ("testModule", "status", "result", "timedOut")}), flush=True)
    if fails:
        for f in fails[:3]:
            print("   FAIL:", f[:220], flush=True)
    return rec


for m in modules:
    name = m["testModule"]
    rec = run_module(m)
    results[name] = rec
    json.dump(list(results.values()), open(results_path, "w", encoding="utf-8"), indent=1)

order = [m["testModule"] for m in plan["modules"]]
lines = ["# OIDF Basic OP conformance run — AuthGlow", "", "| Module | Status | Result |", "|---|---|---|"]
for name in order:
    if name not in results:
        continue
    r = results[name]
    lines.append(f"| {name} | {r.get('status')} | {r.get('result')} |")
open(os.path.join(d, "report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("done:", len(results), "modules recorded")


