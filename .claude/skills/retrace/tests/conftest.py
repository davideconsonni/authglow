from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
FAKE_CODEGRAPH = Path(__file__).resolve().parent / "fake_codegraph.py"

# Tests run without a real CodeGraph index; the fake CLI satisfies the mandatory gate.
os.environ["RETRACE_CODEGRAPH"] = str(FAKE_CODEGRAPH)

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from lib.workspace import init_state  # noqa: E402
from lib.render import render_workspace  # noqa: E402


def run_script(name: str, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / name), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def meta(slug: str = "sign-in", title: str = "Sign in", surfaces: list[str] | None = None) -> str:
    data = {
        "slug": slug,
        "title": title,
        "actor": "Registered user",
        "modules": ["backend"],
        "surfaces": surfaces if surfaces is not None else ["POST /login"],
    }
    return "```retrace-meta\n" + json.dumps(data) + "\n```"


FAILURES = [
    ("Input validation and invalid input", "Verified — rejects malformed input", "E-01"),
    ("Authentication and authorization denied", "Verified — 401 on bad credentials", "E-01"),
    ("Application errors and dependency unavailability", "Not applicable — no external dependency", "—"),
    ("Timeouts", "Not applicable — local synchronous check", "—"),
    ("Partially completed operations", "Not applicable — single write", "—"),
    ("Retries and duplicate requests", "Not applicable — no retry endpoint", "—"),
    ("Concurrency and simultaneous updates", "Not applicable — read only", "—"),
    ("Failed side effects and asynchronous callbacks", "Not applicable — no side effects", "—"),
    ("Rollback and state consistency", "Not applicable — no write", "—"),
]


def failure_table(rows: list[tuple[str, str, str]] | None = None) -> str:
    chosen = rows if rows is not None else FAILURES
    lines = ["| Category | Outcome | Evidence |", "|---|---|---|"]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in chosen]
    return "\n".join(lines)


def capability_page(
    *,
    slug: str = "sign-in",
    req_id: str = "FR-01",
    ac_id: str = "AC-01",
    status: str = "observed",
    basis: str = "verified code evidence",
    rule_id: str = "R1",
    rule_evidence: str = "E-01",
    extra_refs: str = "",
    failures: str | None = None,
    requirements: str | None = None,
    criteria: str | None = None,
    include_failure_section: bool = True,
) -> str:
    reqs = requirements if requirements is not None else (
        "| ID | Type | Status | Rules | Requirement | Criteria | Basis |\n"
        "|---|---|---|---|---|---|---|\n"
        f"| {req_id} | FR | {status} | {rule_id} | Users can sign in with valid credentials. "
        f"| {ac_id} | {basis} |"
    )
    acs = criteria if criteria is not None else (
        "| ID | Requirement | Criterion |\n|---|---|---|\n"
        f"| {ac_id} | {req_id} | Submitting valid credentials returns a successful session. |"
    )
    fail_block = (
        f"## Failure paths\n\n{failures if failures is not None else failure_table()}\n\n"
        if include_failure_section
        else ""
    )
    return f"""{meta(slug=slug)}
# Sign in

## Rebuild brief

A registered user signs in with credentials and receives a session.

{extra_refs}
## Evidence

| ID | Supports | Module | Path | Kind | Locator |
|---|---|---|---|---|---|
| E-01 | {rule_id}, failure paths | backend | auth.py | symbol | login |

## Rules

| ID | Rule | Evidence |
|---|---|---|
| {rule_id} | Valid credentials create a session. | {rule_evidence} |

{fail_block}## Requirements

{reqs}

## Acceptance criteria

{acs}

```retrace-flow
{{"nodes":[{{"id":"entry","label":"Submit credentials"}},{{"id":"check","label":"Verify password"}},{{"id":"out","label":"Issue session"}}],"edges":[{{"from":"entry","to":"check"}},{{"from":"check","to":"out"}}]}}
```
"""


def make_workspace(
    tmp_path: Path,
    page_text: str | None = None,
    *,
    files: dict[str, str] | None = None,
    slug: str = "sign-in",
    findings: str = "# Findings\n\nNo open findings.\n",
    progress: bool = True,
    state: bool = True,
) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    workspace = root / "docs" / "retrace"
    workspace.mkdir(parents=True)
    (workspace / "capabilities").mkdir()
    (root / "backend").mkdir(parents=True, exist_ok=True)
    source = files if files is not None else {
        "backend/auth.py": "def login(username, password):\n    if not username:\n        raise ValueError('missing')\n    return {'ok': True}\n"
    }
    for rel, text in source.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    (workspace / "findings.md").write_text(findings, encoding="utf-8")
    (workspace / "capabilities" / f"{slug}.md").write_text(page_text or capability_page(slug=slug), encoding="utf-8")
    if progress:
        (workspace / "progress.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "mode": "feature",
                    "coverage": "partial",
                    "scope": "sign in",
                    "queue": [],
                    "in_progress": [],
                    "done": [slug],
                    "blocked": [],
                }
            ),
            encoding="utf-8",
        )
    if state:
        init_state(workspace, root, mode="feature", scope="sign in")
    render_workspace(workspace, root)
    return root, workspace


@pytest.fixture
def workspace_factory(tmp_path: Path):
    counter = {"n": 0}

    def factory(page_text: str | None = None, **kwargs: Any) -> tuple[Path, Path]:
        counter["n"] += 1
        folder = tmp_path / f"case-{counter['n']}"
        folder.mkdir()
        return make_workspace(folder, page_text, **kwargs)

    return factory
