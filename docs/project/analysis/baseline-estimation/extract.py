#!/usr/bin/env python3
"""Build a development-time baseline from git history + OpenCode sessions.

Model
-----
L0  commit        classified into a development archetype (files + type + plan ID)
L1  sample        (session, archetype) with the session's active hours apportioned
                  across the archetypes present, proportionally to commit count
L2  work cluster  sessions merged by recency + file/title similarity + plan ID;
                  this is the deliverable-sized unit used by the estimator
L3  overhead      sessions with no commit (analysis, review, deploy, docs...)
                  and rework measured as fix commits landing on recent feat files

Time is *active* time: gaps longer than GAP_MS between messages split a block;
idle hours, nights and weekends are excluded.

Outputs (in this directory):
  items.csv     one row per (session, archetype) sample
  clusters.csv  one row per work cluster
  menu.csv      aggregate rate card per archetype
  stats.json    everything the interactive report needs
  index.html    data block refreshed in place (markers DATA_START / DATA_END)

Usage:
  python docs/project/analysis/baseline-estimation/extract.py
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

GAP_MS = 10 * 60 * 1000
WINDOW_MS = 15 * 60 * 1000
FIX_WINDOW_DAYS = 14
CLUSTER_GAP_DAYS = 5
MIN_ITEM_HOURS = 0.05

TYPE_RE = re.compile(r"^(?P<type>[a-zA-Z]+)(\((?P<scope>[^)]+)\))?!?:\s*(?P<desc>.+)$")
PLAN_ID_RE = re.compile(
    r"\b(PERF|VAPT|OA|COV|SEC|AUTH|RBAC|MFA|OIDC|SAML|INF|DOC)[-_]?(\d{2,3})\b"
)
NOISE_TITLES = re.compile(
    r"^(test|test message|test conversation|system test|greeting|ciao|hello|prova|test api)$", re.I
)
STOPWORDS = set(
    """the and for with from into from this that with out new session project app the
    con per una uno dei delle del della nel nella non sono come questo questa progetto
    implement implementare aggiungere fix errore problema sistema piano plan api test
    file files code codice step punto prima dopo tutto tutti solo anche quando dove
    please help create creare update aggiornare using uso use web page pagina""".split()
)

TEST_HINTS = (
    "backend/tests/", "tests/", "frontend/tests/", "frontend/e2e/", "e2e/",
    "frontend/src/__tests__/",
)
DOC_PREFIXES = ("docs/",)
BACKEND_PREFIXES = ("backend/", "authglow/")
FRONTEND_PREFIXES = ("frontend/",)
INFRA_NAMES = {
    "dockerfile", "docker-compose.yml", "docker-compose.yaml", ".dockerignore",
    "render.yaml", "app.json", "fly.toml", "codecov.yml", ".pre-commit-config.yaml",
    "vercel.json", "netlify.toml",
}
DEP_NAMES = {
    "package.json", "package-lock.json", "uv.lock", "poetry.lock", "requirements.txt",
    "pyproject.toml", "pipfile", "pipfile.lock", "bun.lock",
}
TOOLING_PREFIXES = (".claude/", ".opencode/", ".serena/", ".codegraph/", "scripts/", "checktool/")
CONFIG_HINTS = (
    "tsconfig.json", "vite.config.ts", "vitest.config.ts", "tailwind.config",
    "eslint.config", "postcss.config", "playwright.config", ".env.example",
    "ruff.toml", "mypy.ini",
)

ARCHETYPES = [
    "Pagina / schermata frontend",
    "Componente e UI frontend",
    "Endpoint API",
    "Modulo / servizio backend",
    "Feature full-stack",
    "Bug fix",
    "Refactor",
    "Test e QA",
    "Sicurezza e conformità",
    "Performance",
    "Documentazione",
    "Setup harness agentico",
    "Ambienti e CI/CD",
    "Dipendenze e tooling",
    "Attività mista",
]

HARNESS_PREFIXES = (".claude/", ".opencode/", ".serena/", ".codegraph/", "skills/")
HARNESS_NAMES = {"agents.md", "claude.md", "opencode.json"}
ENV_PREFIXES = (".github/workflows/",)
ENV_NAMES = {
    "dockerfile", "docker-compose.yml", "docker-compose.yaml", ".dockerignore",
    "render.yaml", "app.json", ".env.example", ".pre-commit-config.yaml",
    "fly.toml", "netlify.toml", "vercel.json",
}


def is_harness(path: str) -> bool:
    p = path.lower()
    name = p.rsplit("/", 1)[-1]
    return p.startswith(HARNESS_PREFIXES) or name in HARNESS_NAMES


def is_env(path: str) -> bool:
    p = path.lower()
    name = p.rsplit("/", 1)[-1]
    return p.startswith(ENV_PREFIXES) or name in ENV_NAMES


# --------------------------------------------------------------------------- utils


def run(cmd: list[str], cwd: Path) -> str:
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    ).stdout


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] * (1 - (pos - lo)) + s[hi] * (pos - lo)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def r1(v: float | None) -> float | None:
    return None if v is None else round(v, 1)


def r2(v: float | None) -> float | None:
    return None if v is None else round(v, 2)


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{4,}", text.lower()) if w not in STOPWORDS}


def normalize_path(raw: str) -> str:
    p = raw.strip()
    if "\t" in p:
        p = p.split("\t")[0]
    if "=>" in p:
        if "{" in p and "}" in p:
            pre, rest = p.split("{", 1)
            mid, post = rest.split("}", 1)
            p = pre + mid.split("=>")[-1].strip() + post
        else:
            p = p.split("=>")[-1].strip()
    return p.replace("\\", "/").lstrip("./")


def area_of(path: str) -> str:
    p = path.lower()
    name = p.rsplit("/", 1)[-1]
    if any(p.startswith(x) for x in TEST_HINTS) or ".test." in p or ".spec." in p:
        return "test"
    if any(p.startswith(x) for x in DOC_PREFIXES) or name.endswith(".md"):
        return "docs"
    if name in INFRA_NAMES or any(p.startswith(x) for x in (".github/",)):
        return "infra"
    if name in DEP_NAMES:
        return "deps"
    if any(p.startswith(x) for x in TOOLING_PREFIXES):
        return "tooling"
    if any(h in p for h in CONFIG_HINTS):
        return "config"
    if any(p.startswith(x) for x in BACKEND_PREFIXES):
        return "backend"
    if any(p.startswith(x) for x in FRONTEND_PREFIXES):
        return "frontend"
    return "other"


# --------------------------------------------------------------------------- git


def load_commits(repo: Path) -> list[dict]:
    out = run(
        ["git", "log", "--all", "--no-merges", "--date=unix",
         "--pretty=format:@@@%H\t%ct\t%at\t%s", "--numstat"],
        repo,
    )
    commits: list[dict] = []
    cur: dict | None = None
    for line in out.splitlines():
        if line.startswith("@@@"):
            if cur:
                commits.append(cur)
            head = line[3:].split("\t")
            sha, ct, at, subject = head[0], int(head[1]), int(head[2]), "\t".join(head[3:])
            m = TYPE_RE.match(subject)
            cur = {
                "sha": sha, "ts": ct * 1000, "subject": subject,
                "type": (m.group("type").lower() if m else "other"),
                "scope": (m.group("scope") if m else ""),
                "plan_ids": sorted({f"{a.upper()}-{b}" for a, b in PLAN_ID_RE.findall(subject)}),
                "files": [], "adds": 0, "dels": 0,
            }
        elif cur is not None and line.strip():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            adds, dels, path = parts
            path = normalize_path(path)
            a = int(adds) if adds.isdigit() else 0
            d = int(dels) if dels.isdigit() else 0
            cur["files"].append({"path": path, "area": area_of(path), "adds": a, "dels": d})
            cur["adds"] += a
            cur["dels"] += d
    if cur:
        commits.append(cur)

    status_out = run(
        ["git", "log", "--all", "--no-merges", "--pretty=format:@@@%H", "--name-status"], repo
    )
    added: dict[str, set[str]] = defaultdict(set)
    sha = None
    for line in status_out.splitlines():
        if line.startswith("@@@"):
            sha = line[3:].strip()
        elif sha and line.strip():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0].startswith("A"):
                added[sha].add(normalize_path(parts[-1]))
    for c in commits:
        for f in c["files"]:
            f["is_new"] = f["path"] in added.get(c["sha"], set())
        c["areas"] = Counter(f["area"] for f in c["files"])
        c["new_files"] = [f["path"] for f in c["files"] if f["is_new"]]
    return commits


# ------------------------------------------------------------------------ sessions


def build_blocks(timestamps: list[int], gap_ms: int = GAP_MS) -> list[tuple[int, int]]:
    ts = sorted(set(timestamps))
    if not ts:
        return []
    blocks: list[tuple[int, int]] = []
    start = prev = ts[0]
    for t in ts[1:]:
        if t - prev > gap_ms:
            blocks.append((start, prev))
            start = t
        prev = t
    blocks.append((start, prev))
    return blocks


def load_sessions(db: Path, project_id: str, gap_ms: int = GAP_MS) -> list[dict]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=5000")
    cur = con.cursor()
    rows = cur.execute(
        """
        select id, title, time_created, time_updated, cost, tokens_input, tokens_output
        from session_v2 where project_id = ? and parent_id is null
        """,
        (project_id,),
    ).fetchall()
    sessions = []
    for r in rows:
        stamps = [
            x[0]
            for x in cur.execute(
                """
                select time_created from session_message where session_id = ?
                union select time_created from message where session_id = ?
                """,
                (r["id"], r["id"]),
            )
        ]
        blocks = build_blocks(stamps, gap_ms)
        sessions.append(
            {
                "id": r["id"],
                "title": (r["title"] or "").strip(),
                "created": r["time_created"],
                "updated": r["time_updated"],
                "cost": r["cost"] or 0.0,
                "n_messages": len(stamps),
                "blocks": blocks,
                "active_ms": sum(b - a for a, b in blocks),
            }
        )
    con.close()
    return sessions


def attribute(commits: list[dict], sessions: list[dict]) -> tuple[dict, list[dict]]:
    intervals = [(a - WINDOW_MS, b + WINDOW_MS, s["id"]) for s in sessions for a, b in s["blocks"]]
    by_session: dict[str, list[dict]] = defaultdict(list)
    orphans: list[dict] = []
    for c in commits:
        best, best_overlap = None, -1
        for a, b, sid in intervals:
            if a <= c["ts"] <= b:
                overlap = min(b, c["ts"]) - max(a, c["ts"])
                if overlap > best_overlap:
                    best, best_overlap = sid, overlap
        (by_session[best] if best else orphans).append(c)
    return by_session, orphans


# -------------------------------------------------------------------- classification


def count_added_routes(repo: Path, c: dict) -> int:
    """Added @router.* decorators in this commit (endpoints really exposed)."""
    api_files = [
        f["path"] for f in c["files"]
        if f["area"] == "backend" and "/api/" in f["path"] and f["path"].endswith(".py")
    ]
    if not api_files:
        return 0
    diff = run(["git", "show", "--unified=0", "--format=", c["sha"], "--", *api_files], repo)
    return len(re.findall(r"^\+(?!\+\+)\s*@router\.(?:get|post|put|patch|delete)\(", diff, re.M))


def classify_commit(c: dict) -> str:
    area = Counter(f["area"] for f in c["files"])
    total = sum(area.values()) or 1
    share = {k: v / total for k, v in area.items()}
    subject = c["subject"].lower()
    ids = {pid.split("-")[0] for pid in c["plan_ids"]}
    new = [p.lower() for p in c["new_files"]]

    if share.get("test", 0) >= 0.6 or (c["type"] == "test" and share.get("test", 0) >= 0.3):
        return "Test e QA"
    total_files = len(c["files"]) or 1
    harness_share = sum(1 for f in c["files"] if is_harness(f["path"])) / total_files
    env_share = sum(1 for f in c["files"] if is_env(f["path"])) / total_files
    if harness_share >= 0.4:
        return "Setup harness agentico"
    if env_share >= 0.4:
        return "Ambienti e CI/CD"
    if share.get("docs", 0) >= 0.6:
        return "Documentazione"
    if share.get("infra", 0) + share.get("tooling", 0) >= 0.5:
        return "Ambienti e CI/CD"
    if share.get("deps", 0) + share.get("config", 0) >= 0.5:
        return "Dipendenze e tooling"
    if ids & {"VAPT", "SEC"} or any(
        k in subject for k in ("csrf", "csp", "xss", "vulnerab", "security", "hardcoded secret")
    ):
        return "Sicurezza e conformità"
    if "PERF" in ids or any(k in subject for k in ("performance", "latenza", "lentezza", "cache")):
        return "Performance"

    fe, be = share.get("frontend", 0), share.get("backend", 0)
    fe_new_page = any(
        ("/pages/" in p or "/routes/" in p)
        and p.endswith((".tsx", ".jsx"))
        and ".test." not in p
        and ".spec." not in p
        for p in new
    )
    routes = c.get("routes_added", 0)

    if c["type"] == "fix":
        return "Bug fix" if (fe + be) < 0.85 or c["adds"] + c["dels"] < 250 else "Feature full-stack"
    if c["type"] == "refactor" and fe + be > 0.3:
        return "Refactor"
    if routes and fe > 0.2:
        return "Feature full-stack"
    if routes:
        return "Endpoint API"
    if fe_new_page and fe >= 0.4:
        return "Pagina / schermata frontend"
    if fe >= 0.6 and be < 0.15:
        return "Componente e UI frontend"
    if be >= 0.6 and fe < 0.15:
        return "Modulo / servizio backend"
    if fe > 0.15 and be > 0.15:
        return "Feature full-stack"
    if c["type"] == "style":
        return "Componente e UI frontend"
    if share.get("other", 0) > 0.5:
        return "Attività mista"
    return "Modulo / servizio backend" if be > fe else "Componente e UI frontend"


# --------------------------------------------------------------------- clustering


def build_clusters(sessions: list[dict], by_session: dict, sample_hours: dict) -> list[dict]:
    """Merge temporally close sessions that look like the same workstream."""
    rows = []
    for s in sessions:
        cs = by_session.get(s["id"], [])
        if not cs:
            continue
        hours = s["active_ms"] / 3_600_000
        files = {
            f["path"] for c in cs for f in c["files"]
            if f["area"] in ("backend", "frontend")
        }
        rows.append(
            {
                "id": s["id"], "title": s["title"], "start": s["created"], "end": s["updated"],
                "hours": hours, "files": files, "tokens": tokens(s["title"]),
                "ids": {p for c in cs for p in c["plan_ids"]},
                "arch_hours": sample_hours.get(s["id"], {}),
            }
        )
    rows.sort(key=lambda r: r["start"])

    clusters: list[dict] = []
    for r in rows:
        best, best_score = None, 0.0
        for cl in clusters:
            if (r["start"] - cl["end"]) / 86_400_000 > CLUSTER_GAP_DAYS:
                continue
            jf = len(r["files"] & cl["files"]) / max(1, len(r["files"] | cl["files"]))
            jt = len(r["tokens"] & cl["tokens"]) / max(1, len(r["tokens"] | cl["tokens"]))
            same_id = bool(r["ids"] & cl["ids"])
            score = 1.0 if same_id else max(jf, jt)
            if score > best_score:
                best, best_score = cl, score
        if best is not None and best_score >= 0.3:
            best["sessions"].append(r["id"])
            best["titles"].append(r["title"])
            best["files"] |= r["files"]
            best["tokens"] |= r["tokens"]
            best["ids"] |= r["ids"]
            best["end"] = max(best["end"], r["end"])
            best["hours"] += r["hours"]
            for a, h in r["arch_hours"].items():
                best["arch"][a] += h
        else:
            clusters.append(
                {
                    "sessions": [r["id"]], "titles": [r["title"]],
                    "start": r["start"], "end": r["end"], "hours": r["hours"],
                    "files": set(r["files"]), "tokens": set(r["tokens"]), "ids": set(r["ids"]),
                    "arch": Counter(r["arch_hours"]),
                }
            )
    for i, cl in enumerate(clusters, 1):
        cl["id"] = f"W{i:03d}"
        cl["archetype"] = cl["arch"].most_common(1)[0][0] if cl["arch"] else "Attività mista"
    return clusters


# --------------------------------------------------------------------------- main


def calibration(repo: Path) -> dict:
    """Top-down denominators: how much delivered surface the measured hours bought."""
    skip = {".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
    backend = [
        p for p in (repo / "backend").rglob("*.py")
        if "tests" not in p.parts and not (skip & set(p.parts))
    ]
    endpoints = 0
    for p in backend:
        text = p.read_text(encoding="utf-8", errors="replace")
        endpoints += len(re.findall(r"@router\.(?:get|post|put|patch|delete)\(", text))

    def tsx_count(folder: str) -> int:
        base = repo / "frontend" / "src" / folder
        if not base.exists():
            return 0
        return sum(
            1 for p in base.rglob("*.tsx")
            if ".test." not in p.name and ".spec." not in p.name
        )

    def loc(paths) -> int:
        total = 0
        for p in paths:
            with p.open(encoding="utf-8", errors="replace") as fh:
                total += sum(1 for _ in fh)
        return total

    fe_src = [
        p for p in (repo / "frontend" / "src").rglob("*")
        if p.suffix in (".ts", ".tsx") and ".test." not in p.name
        and not (skip & set(p.parts))
    ]
    be_tests = [
        p for p in (repo / "backend" / "tests").rglob("test_*.py")
        if not (skip & set(p.parts))
    ]
    test_functions = sum(
        len(re.findall(r"^\s*(?:async\s+)?def test_", p.read_text(encoding="utf-8", errors="replace"), re.M))
        for p in be_tests
    )
    fe_tests = [
        p for p in (repo / "frontend" / "src").rglob("*")
        if p.suffix in (".ts", ".tsx") and ".test." in p.name
    ]
    test_functions += sum(
        len(re.findall(r"\b(?:it|test)\(", p.read_text(encoding="utf-8", errors="replace")))
        for p in fe_tests
    )

    return {
        "endpoints": endpoints,
        "pages": tsx_count("pages"),
        "components": tsx_count("components"),
        "backend_loc": loc(backend),
        "frontend_loc": loc(fe_src),
        "tests": test_functions,
    }


def sensitivity(
    commits: list[dict], db: Path, project_id: str, gaps: tuple[int, ...]
) -> list[dict]:
    """Recompute hours and medians for different inactivity thresholds.

    Only the block splitting changes: commits and their classification are fixed.
    """
    out = []
    for gap in gaps:
        sessions = load_sessions(db, project_id, gap_ms=gap * 60_000)
        by_session, orphans = attribute(commits, sessions)

        sample_hours: dict[str, dict[str, float]] = {}
        impl_hours = 0.0
        total_active = 0.0
        for s in sessions:
            cs = by_session.get(s["id"], [])
            hours = s["active_ms"] / 3_600_000
            title = s["title"]
            if hours < MIN_ITEM_HOURS:
                continue
            if NOISE_TITLES.match(title) and not cs:
                continue
            if "baseline dei tempi" in title.lower():
                continue
            total_active += hours
            if not cs:
                continue
            counts = Counter(c["archetype"] for c in cs)
            weights = {
                arch: sum(
                    max(1, min(c["adds"] + c["dels"], 1500))
                    for c in cs if c["archetype"] == arch
                )
                for arch in counts
            }
            total_w = sum(weights.values()) or 1
            sample_hours[s["id"]] = {}
            for arch in counts:
                share = hours * weights[arch] / total_w
                sample_hours[s["id"]][arch] = share
                impl_hours += share

        clusters = build_clusters(sessions, by_session, sample_hours)
        medians = {}
        for arch in ARCHETYPES:
            rows = [c["hours"] for c in clusters if c["archetype"] == arch]
            if rows:
                medians[arch] = r1(quantile(rows, 0.5))
        out.append(
            {
                "gap_minutes": gap,
                "active_hours": r1(total_active),
                "implementation_hours": r1(impl_hours),
                "clusters": len(clusters),
                "coverage_pct": r1(100 * (len(commits) - len(orphans)) / len(commits)),
                "medians": medians,
            }
        )
    return out


def day_stats(sessions: list[dict], by_session: dict) -> dict:
    """How the active hours are spread over calendar days (local time).

    This is the bridge between measured hours and 'giornate uomo': it shows how many
    distinct days were touched and how many hours each of them really contained.
    """
    per_day: dict = defaultdict(float)
    for s in sessions:
        hours = s["active_ms"] / 3_600_000
        if hours < MIN_ITEM_HOURS:
            continue
        if NOISE_TITLES.match(s["title"]) and not by_session.get(s["id"]):
            continue
        if "baseline dei tempi" in s["title"].lower():
            continue
        for a, b in s["blocks"]:
            t = a
            while t < b:
                day = datetime.fromtimestamp(t / 1000)
                midnight = day.replace(hour=0, minute=0, second=0, microsecond=0)
                next_midnight = int(midnight.timestamp() * 1000) + 86_400_000
                end = min(b, next_midnight)
                per_day[day.date()] += (end - t) / 3_600_000
                t = end

    values = list(per_day.values())
    if not values:
        return {}
    weekend = [v for d, v in per_day.items() if d.weekday() >= 5]
    weekdays = [v for d, v in per_day.items() if d.weekday() < 5]
    buckets = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 6), (6, 9), (9, 99)]

    return {
        "days": len(values),
        "hours": r1(sum(values)),
        "median_h": r1(quantile(values, 0.5)),
        "mean_h": r1(statistics.fmean(values)),
        "weekdays": len(weekdays),
        "weekday_hours": r1(sum(weekdays)),
        "weekend_days": len(weekend),
        "weekend_hours": r1(sum(weekend)),
        "weekend_share_pct": r1(100 * sum(weekend) / sum(values)),
        "buckets": [
            {"label": f"{lo}-{hi} h", "days": sum(1 for v in values if lo <= v < hi)}
            for lo, hi in buckets
        ],
        "top": [
            {"date": str(d), "hours": r1(v)}
            for d, v in sorted(per_day.items(), key=lambda kv: -kv[1])[:5]
        ],
    }


def build_catalog(menu: list[dict], cal: dict, impl_hours: float,
                  overhead_rows: list[dict], harness_h: float, env_h: float) -> dict:
    """Additive per-artifact costs: split hours by layer, then by artifacts produced."""
    share = {m["archetype"]: m["share_pct"] for m in menu}
    half = 0.5 * (share.get("Feature full-stack", 0) + share.get("Attività mista", 0))
    backend = sum(
        share.get(a, 0)
        for a in ("Modulo / servizio backend", "Endpoint API", "Sicurezza e conformità",
                  "Performance", "Refactor", "Bug fix")
    ) + half
    frontend = sum(
        share.get(a, 0) for a in ("Componente e UI frontend", "Pagina / schermata frontend")
    ) + half
    test = share.get("Test e QA", 0)
    docs = share.get("Documentazione", 0)
    infra = share.get("Ambienti e CI/CD", 0) + share.get("Dipendenze e tooling", 0)

    backend_h = impl_hours * backend / 100
    frontend_h = impl_hours * frontend / 100

    harness = harness_h
    envs = env_h
    kickoff = next((r["hours"] for r in overhead_rows if r["label"].startswith("Analisi")), 0)

    return {
        "domain_pct": {
            "backend": r1(backend), "frontend": r1(frontend), "test": r1(test),
            "docs": r1(docs), "infra": r1(infra),
        },
        "unit": {
            "endpoint": r2(backend_h / cal["endpoints"]) if cal["endpoints"] else 0,
            "page": r2(0.6 * frontend_h / cal["pages"]) if cal["pages"] else 0,
            "component": r2(0.4 * frontend_h / cal["components"]) if cal["components"] else 0,
        },
        "setup": {"harness_h": r1(harness), "env_h": r1(envs), "kickoff_h": r1(kickoff)},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[4]))
    ap.add_argument("--db", default=str(Path.home() / ".local/share/opencode/opencode.db"))
    ap.add_argument("--project", default="authglow")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    out_dir = Path(__file__).resolve().parent
    print(f"repo: {repo}")

    commits = load_commits(repo)
    print(f"commits: {len(commits)}")

    db = Path(args.db)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    proj = con.execute(
        "select id, worktree from project where lower(worktree) like ?",
        (f"%{args.project.lower()}%",),
    ).fetchall()
    con.close()
    if not proj:
        raise SystemExit(f"project '{args.project}' not found in {db}")
    project_id = proj[0]["id"]
    print(f"project: {proj[0]['worktree']} ({project_id})")

    sessions = load_sessions(db, project_id)
    by_session, orphans = attribute(commits, sessions)
    print(
        f"sessions: {len(sessions)}  attributed commits: {len(commits) - len(orphans)} "
        f"({100 * (len(commits) - len(orphans)) / len(commits):.0f}%)  orphans: {len(orphans)}"
    )

    for c in commits:
        c["routes_added"] = count_added_routes(repo, c)
    for c in commits:
        c["archetype"] = classify_commit(c)

    harness_hours = 0.0
    env_hours = 0.0

    # ---- L1 samples + L2 clusters
    items: list[dict] = []
    sample_hours: dict[str, dict[str, float]] = {}
    commit_hours: dict[str, float] = defaultdict(float)
    no_commit: list[dict] = []
    for s in sessions:
        cs = by_session.get(s["id"], [])
        hours = s["active_ms"] / 3_600_000
        title = s["title"]
        if hours < MIN_ITEM_HOURS:
            continue
        if NOISE_TITLES.match(title) and not cs:
            continue
        if "baseline dei tempi" in title.lower():
            continue
        if not cs:
            no_commit.append(
                {"session": s["id"], "title": title or "(senza titolo)",
                 "start": iso(s["created"]), "start_ts": s["created"],
                 "archetype": "Sessione senza commit", "hours": round(hours, 2),
                 "commits": 0, "files": 0, "loc_add": 0, "loc_del": 0,
                 "share_of_session": 1.0, "plan_ids": "", "shas": "", "has_commit": False}
            )
            continue
        counts = Counter(c["archetype"] for c in cs)
        weights = {
            arch: sum(max(1, min(c["adds"] + c["dels"], 1500)) for c in cs if c["archetype"] == arch)
            for arch in counts
        }
        total = sum(weights.values()) or 1
        sample_hours[s["id"]] = {}
        for arch, n in counts.items():
            part = [c for c in cs if c["archetype"] == arch]
            share_h = hours * weights[arch] / total
            sample_hours[s["id"]][arch] = share_h
            for c in part:
                commit_hours[c["sha"]] += share_h / max(1, len(part))
            files = {f["path"] for c in part for f in c["files"]}
            items.append(
                {"session": s["id"], "title": title or "(senza titolo)",
                 "start": iso(s["created"]), "start_ts": s["created"], "archetype": arch,
                 "hours": round(share_h, 2), "commits": n, "files": len(files),
                 "loc_add": sum(c["adds"] for c in part),
                 "loc_del": sum(c["dels"] for c in part),
                 "share_of_session": round(weights[arch] / total, 2),
                 "plan_ids": ",".join(sorted({p for c in part for p in c["plan_ids"]})),
                 "shas": " ".join(c["sha"][:7] for c in part), "has_commit": True}
            )

    samples = [i for i in items if i["has_commit"]]
    impl_hours = sum(i["hours"] for i in samples)
    no_commit_hours = sum(i["hours"] for i in no_commit)
    total_active = impl_hours + no_commit_hours

    harness_hours = sum(
        commit_hours.get(c["sha"], 0.0)
        for c in commits
        if any(is_harness(f["path"]) for f in c["files"])
    )
    env_hours = sum(
        commit_hours.get(c["sha"], 0.0)
        for c in commits
        if any(is_env(f["path"]) for f in c["files"])
    )

    clusters = build_clusters(sessions, by_session, sample_hours)

    # ---- rework per cluster: later fix commits touching the same files
    commit_files = {f["path"] for c in commits for f in c["files"]}
    fixes = [c for c in commits if c["type"] == "fix"]
    for cl in clusters:
        cl["files"] &= commit_files
        deadline = cl["end"] + FIX_WINDOW_DAYS * 86_400_000
        touched = [
            c for c in fixes
            if cl["end"] < c["ts"] <= deadline
            and any(f["path"] in cl["files"] for f in c["files"])
        ]
        cl["rework_commits"] = len(touched)
        cl["reworked"] = bool(touched)
        cl["days_span"] = round((cl["end"] - cl["start"]) / 86_400_000, 1)

    # ---- rate card per archetype (cluster level = deliverable unit)
    menu = []
    for arch in ARCHETYPES:
        rows = [c for c in clusters if c["archetype"] == arch]
        if not rows:
            continue
        hours = [c["hours"] for c in rows]
        n = len(rows)
        menu.append(
            {
                "archetype": arch,
                "n": n,
                "median_h": r1(quantile(hours, 0.5)),
                "p25_h": r1(quantile(hours, 0.25)),
                "p75_h": r1(quantile(hours, 0.75)),
                "mean_h": r1(statistics.fmean(hours)),
                "total_hours": r1(sum(hours)),
                "share_pct": r1(100 * sum(hours) / impl_hours),
                "median_sessions": r1(quantile([len(c["sessions"]) for c in rows], 0.5)),
                "median_days_span": r1(quantile([c["days_span"] for c in rows], 0.5)),
                "rework_pct": r1(100 * sum(1 for c in rows if c["reworked"]) / n),
                "confidence": "alta" if n >= 15 else "media" if n >= 8 else "bassa",
                "samples": [
                    {"title": c["titles"][0][:80], "hours": r1(c["hours"]), "sessions": len(c["sessions"])}
                    for c in sorted(rows, key=lambda x: -x["hours"])[:5]
                ],
            }
        )
    menu.sort(key=lambda m: -m["total_hours"])

    # ---- overhead: sessions with no commit, by intent
    buckets: dict[str, list[float]] = defaultdict(list)
    for i in no_commit:
        t = i["title"].lower()
        if any(k in t for k in ("piano", "plan", "analisi", "assessment", "review", "revision", "verifica", "audit")):
            buckets["Analisi, review e pianificazione"].append(i["hours"])
        elif any(k in t for k in ("deploy", "cloud", "render", "docker", "porta", "pipeline", "codecov", "badge")):
            buckets["Deploy e infrastruttura"].append(i["hours"])
        elif any(k in t for k in ("readme", "docs", "documentaz", "architettura", "guida")):
            buckets["Documentazione"].append(i["hours"])
        elif any(k in t for k in ("test", "pytest", "playwright", "coverage")):
            buckets["Test e QA"].append(i["hours"])
        else:
            buckets["Altro / esplorazione"].append(i["hours"])

    # ---- rework at commit level
    last_feat: dict[str, int] = {}
    rework_commits = 0
    for c in sorted(commits, key=lambda x: x["ts"]):
        if c["type"] == "feat":
            for f in c["files"]:
                last_feat[f["path"]] = c["ts"]
        elif c["type"] == "fix":
            if any(
                0 <= c["ts"] - last_feat[f["path"]] <= FIX_WINDOW_DAYS * 86_400_000
                for f in c["files"] if f["path"] in last_feat
            ):
                rework_commits += 1

    fix_total = sum(1 for c in commits if c["type"] == "fix")
    feat_total = sum(1 for c in commits if c["type"] == "feat")

    # ---- monthly plausibility
    monthly: dict[str, dict] = defaultdict(lambda: {"commits": 0, "hours": 0.0})
    for c in commits:
        monthly[datetime.fromtimestamp(c["ts"] / 1000, tz=timezone.utc).strftime("%Y-%m")]["commits"] += 1
    for i in items:
        monthly[i["start"][:7]]["hours"] += i["hours"]

    overhead_rows = [
        {"label": k, "hours": r1(sum(v)), "sessions": len(v)}
        for k, v in sorted(buckets.items(), key=lambda kv: -sum(kv[1]))
    ]

    stats = {
        "meta": {
            "generated": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "repo": str(repo),
            "project": proj[0]["worktree"],
            "gap_minutes": GAP_MS // 60000,
            "window_minutes": WINDOW_MS // 60000,
            "cluster_gap_days": CLUSTER_GAP_DAYS,
            "fix_window_days": FIX_WINDOW_DAYS,
            "first_commit": iso(min(c["ts"] for c in commits)),
            "last_commit": iso(max(c["ts"] for c in commits)),
        },
        "totals": {
            "commits": len(commits), "feat": feat_total, "fix": fix_total,
            "sessions": len(sessions), "samples": len(samples), "clusters": len(clusters),
            "sessions_with_commits": len({i["session"] for i in samples}),
            "sessions_without_commits": len(no_commit),
            "active_hours": r1(total_active),
            "implementation_hours": r1(impl_hours),
            "orphan_commits": len(orphans),
            "coverage_pct": r1(100 * (len(commits) - len(orphans)) / len(commits)),
            "minutes_per_commit": r1(impl_hours * 60 / max(1, len(commits) - len(orphans))),
            "calendar_days": r1((max(i["start_ts"] for i in items) - min(i["start_ts"] for i in items)) / 86_400_000),
        },
        "overhead": {
            "rows": [
                {"label": k, "hours": r1(sum(v)), "sessions": len(v),
                 "share_pct": r1(100 * sum(v) / total_active)}
                for k, v in sorted(buckets.items(), key=lambda kv: -sum(kv[1]))
            ],
            "share_pct_of_total": r1(100 * sum(sum(v) for v in buckets.values()) / total_active),
        },
        "rework": {
            "fix_total": fix_total,
            "fix_touching_recent_feat": rework_commits,
            "share_pct": r1(100 * rework_commits / max(1, fix_total)),
            "fix_vs_feat": r1(fix_total / max(1, feat_total)),
            "clusters_reworked_pct": r1(100 * sum(1 for c in clusters if c["reworked"]) / max(1, len(clusters))),
        },
        "menu": menu,
        "catalog": build_catalog(menu, calibration(repo), impl_hours, overhead_rows,
                                  harness_hours, env_hours),
        "days": day_stats(sessions, by_session),
        "sensitivity": sensitivity(commits, db, project_id, (5, 15, 30, 60)),
        "calibration": calibration(repo),
        "monthly": [
            {"month": k, "commits": v["commits"], "hours": r1(v["hours"]),
             "commits_per_hour": r1(v["commits"] / v["hours"]) if v["hours"] else None}
            for k, v in sorted(monthly.items())
        ],
        "orphans": [
            {"sha": c["sha"][:7], "subject": c["subject"][:100], "date": iso(c["ts"]), "type": c["type"]}
            for c in sorted(orphans, key=lambda x: x["ts"])
        ],
    }

    (out_dir / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), "utf-8")

    with (out_dir / "items.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(items[0].keys()))
        w.writeheader()
        w.writerows(sorted(items, key=lambda x: x["start"]))

    with (out_dir / "clusters.csv").open("w", newline="", encoding="utf-8") as fh:
        cols = ["id", "archetype", "hours", "sessions", "titles", "start", "end", "days_span",
                "rework_commits", "files", "ids"]
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for cl in sorted(clusters, key=lambda x: x["start"]):
            w.writerow({
                "id": cl["id"], "archetype": cl["archetype"], "hours": r1(cl["hours"]),
                "sessions": len(cl["sessions"]), "titles": " | ".join(cl["titles"])[:300],
                "start": iso(cl["start"]), "end": iso(cl["end"]), "days_span": cl["days_span"],
                "rework_commits": cl["rework_commits"], "files": len(cl["files"]),
                "ids": ",".join(sorted(cl["ids"])),
            })

    with (out_dir / "menu.csv").open("w", newline="", encoding="utf-8") as fh:
        cols = ["archetype", "n", "median_h", "p25_h", "p75_h", "mean_h", "total_hours",
                "share_pct", "median_sessions", "median_days_span", "rework_pct", "confidence"]
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(menu)

    html_path = out_dir / "index.html"
    if html_path.exists():
        html = html_path.read_text(encoding="utf-8")
        block = f"/*DATA_START*/window.BASELINE = {json.dumps(stats, ensure_ascii=False)};/*DATA_END*/"
        html = re.sub(r"/\*DATA_START\*/.*?/\*DATA_END\*/", lambda _: block, html, flags=re.S)
        html_path.write_text(html, encoding="utf-8")
        print("index.html data refreshed")

    print("\n== MENU (cluster level) ==")
    for m in menu:
        print(
            f"{m['archetype']:<34} n={m['n']:>3} med={m['median_h']:>5}h "
            f"p25={m['p25_h']:>5} p75={m['p75_h']:>5} rework={m['rework_pct']:>4}% "
            f"[{m['confidence']}]"
        )
    print(
        f"\nactive {stats['totals']['active_hours']}h  impl {stats['totals']['implementation_hours']}h  "
        f"clusters {len(clusters)}  no-commit {stats['overhead']['share_pct_of_total']}%  "
        f"reworked {stats['rework']['clusters_reworked_pct']}%"
    )
    print("\n== SENSIBILITÀ SOGLIA ==")
    for row in stats["sensitivity"]:
        print(
            f"gap {row['gap_minutes']:>2} min: {row['active_hours']:>6}h attive, "
            f"{row['implementation_hours']:>6}h impl, {row['clusters']:>3} unità, "
            f"copertura {row['coverage_pct']}%"
        )


if __name__ == "__main__":
    main()
