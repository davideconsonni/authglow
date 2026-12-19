"""State manifest, progress queue and incremental planning."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from .core import (
    excerpt_fingerprint,
    file_fingerprint,
    load_json,
    read_lines,
    today,
    utcnow_iso,
    write_json,
)
from .locators import LocatorError, resolve_evidence_path, resolve_locator
from .model import SCHEMA_PROGRESS, SCHEMA_STATE, capability_files, parse_capability

STATE_NAME = ".retrace-state.json"
PROGRESS_NAME = "progress.json"
IDS_NAME = ".retrace-ids.json"


def state_path(workspace: Path) -> Path:
    return workspace / STATE_NAME


def progress_path(workspace: Path) -> Path:
    return workspace / PROGRESS_NAME


def load_state(workspace: Path) -> dict[str, Any]:
    data = load_json(state_path(workspace), None)
    if not isinstance(data, dict):
        return {"schema": SCHEMA_STATE, "workspace": {}, "capabilities": {}}
    return data


def resolve_capability_evidence(root: Path, page: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for row in page["evidence"]:
        ev_id = row.get("id", "")
        if ev_id in seen:
            errors.append(f"{page['slug']}: duplicate evidence id {ev_id}")
            continue
        seen.add(ev_id)
        module = row.get("module") or "."
        path = row.get("path", "")
        kind = row.get("kind", "")
        value = row.get("locator", "")
        try:
            located = resolve_locator(root, module, path, kind, value)
        except LocatorError as exc:
            errors.append(f"{page['slug']} {ev_id}: {exc}")
            continue
        records.append(
            {
                "id": ev_id,
                "module": module,
                "path": path,
                "kind": kind,
                "value": value,
                "lines": located["lines"],
                "file_fingerprint": located["file_fingerprint"],
                "fingerprint": located["fingerprint"],
            }
        )
    return records, errors


def init_state(
    workspace: Path,
    root: Path,
    capability: Optional[str] = None,
    mode: Optional[str] = None,
    coverage: Optional[str] = None,
    scope: Optional[str] = None,
) -> tuple[dict[str, Any], list[str]]:
    existing = load_state(workspace)
    state = {
        "schema": SCHEMA_STATE,
        "workspace": dict(existing.get("workspace") or {}),
        "capabilities": dict(existing.get("capabilities") or {}),
    }
    errors: list[str] = []
    pages = capability_files(workspace)
    if capability:
        pages = [p for p in pages if p.stem == capability]
        if not pages:
            return state, [f"capability page not found: capabilities/{capability}.md"]
    keep_slugs = {p.stem for p in pages}
    if not capability:
        state["capabilities"] = {
            slug: rec for slug, rec in state["capabilities"].items() if slug in keep_slugs
        }

    modules: set[str] = set()
    for path in pages:
        page = parse_capability(path)
        if page["errors"]:
            errors.extend(page["errors"])
            continue
        records, ev_errors = resolve_capability_evidence(root, page)
        errors.extend(ev_errors)
        if ev_errors:
            continue
        old = (existing.get("capabilities") or {}).get(page["slug"]) or {}
        analysed = today()
        same = old.get("evidence") == records
        if same and old.get("analyzed_at"):
            analysed = old["analyzed_at"]
        state["capabilities"][page["slug"]] = {
            "analyzed_at": analysed,
            "modules": page["meta"].get("modules", []),
            "surfaces": page["meta"].get("surfaces", []),
            "evidence": records,
            "freshness": "current",
            "freshness_note": "",
        }
        modules.update(str(m) for m in page["meta"].get("modules", []))

    meta = state["workspace"]
    meta.setdefault("mode", mode or "feature")
    meta.setdefault("coverage", coverage or "partial")
    meta.setdefault("scope", scope or "")
    meta["modules"] = sorted({m for rec in state["capabilities"].values() for m in rec.get("modules", [])})
    if mode:
        meta["mode"] = mode
    if coverage:
        meta["coverage"] = coverage
    if scope is not None:
        meta["scope"] = scope
    meta["last_run"] = {
        "at": today(),
        "scope": meta.get("scope", ""),
        "mode": meta.get("mode", "feature"),
    }
    write_json(state_path(workspace), state)
    return state, errors


def init_progress(
    workspace: Path,
    mode: str,
    scope: str,
    queue: list[str],
) -> dict[str, Any]:
    data = {
        "schema": SCHEMA_PROGRESS,
        "mode": mode,
        "coverage": "complete" if mode == "full" and not queue else "partial",
        "scope": scope,
        "queue": list(dict.fromkeys(queue)),
        "in_progress": [],
        "done": [],
        "blocked": [],
        "updated_at": utcnow_iso(),
    }
    save_progress(workspace, data)
    return data


def load_progress(workspace: Path) -> Optional[dict[str, Any]]:
    data = load_json(progress_path(workspace), None)
    return data if isinstance(data, dict) else None


def save_progress(workspace: Path, data: dict[str, Any]) -> None:
    data["schema"] = SCHEMA_PROGRESS
    data["updated_at"] = utcnow_iso()
    write_json(progress_path(workspace), data)


def _all_slugs(data: dict[str, Any]) -> set[str]:
    slugs = set(data.get("queue", [])) | set(data.get("done", []))
    slugs |= {x.get("slug") for x in data.get("in_progress", []) if isinstance(x, dict)}
    slugs |= {x.get("slug") for x in data.get("blocked", []) if isinstance(x, dict)}
    return {s for s in slugs if s}


def claim(workspace: Path, slug: Optional[str] = None) -> dict[str, Any]:
    data = load_progress(workspace)
    if data is None:
        raise ValueError("progress.json missing")
    if data.get("in_progress"):
        raise ValueError("capability already in progress; finish or fail it first")
    queue = data.setdefault("queue", [])
    if slug is None:
        if not queue:
            raise ValueError("queue is empty")
        slug = queue[0]
    if slug in data.get("done", []):
        raise ValueError(f"{slug} is already done")
    if slug not in queue:
        raise ValueError(f"{slug} is not in queue")
    queue.remove(slug)
    data["in_progress"] = [{"slug": slug, "started_at": utcnow_iso()}]
    save_progress(workspace, data)
    return data


def complete(workspace: Path, slug: str) -> dict[str, Any]:
    data = load_progress(workspace)
    if data is None:
        raise ValueError("progress.json missing")
    active = [x for x in data.get("in_progress", []) if x.get("slug") == slug]
    if not active:
        raise ValueError(f"{slug} is not in progress")
    data["in_progress"] = [x for x in data.get("in_progress", []) if x.get("slug") != slug]
    if slug not in data.get("done", []):
        data.setdefault("done", []).append(slug)
    save_progress(workspace, data)
    return data


def fail(workspace: Path, slug: str, reason: str) -> dict[str, Any]:
    data = load_progress(workspace)
    if data is None:
        raise ValueError("progress.json missing")
    data["in_progress"] = [x for x in data.get("in_progress", []) if x.get("slug") != slug]
    if slug in data.get("queue", []):
        data["queue"].remove(slug)
    data.setdefault("blocked", []).append({"slug": slug, "reason": reason, "at": utcnow_iso()})
    save_progress(workspace, data)
    return data


def validate_progress(data: dict[str, Any], workspace: Path) -> list[str]:
    errors: list[str] = []
    if data.get("schema") != SCHEMA_PROGRESS:
        errors.append(f"progress.json schema must be {SCHEMA_PROGRESS}")
    if data.get("mode") not in ("quick", "feature", "full"):
        errors.append("progress.mode must be quick, feature or full")
    queue = data.get("queue")
    done = data.get("done")
    active = data.get("in_progress")
    blocked = data.get("blocked")
    if not isinstance(queue, list) or not isinstance(done, list):
        errors.append("progress.queue and progress.done must be lists")
        return errors
    if not isinstance(active, list) or not isinstance(blocked, list):
        errors.append("progress.in_progress and progress.blocked must be lists")
        return errors
    qset, dset = set(queue), set(done)
    aset = {x.get("slug") for x in active if isinstance(x, dict)}
    bset = {x.get("slug") for x in blocked if isinstance(x, dict)}
    for label, values in (("queue", qset), ("done", dset), ("in_progress", aset), ("blocked", bset)):
        if len(values) != len([x for x in (queue if label == "queue" else done if label == "done" else active if label == "in_progress" else blocked)]):
            errors.append(f"progress.{label} contains duplicate slugs")
    names = ["queue", "done", "in_progress", "blocked"]
    sets = [qset, dset, aset, bset]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            overlap = sets[i] & sets[j]
            if overlap:
                errors.append(
                    f"progress.{names[i]} and progress.{names[j]} overlap: {', '.join(sorted(overlap))}"
                )
    for slug in dset:
        if not (workspace / "capabilities" / f"{slug}.md").is_file():
            errors.append(f"progress.done capability has no page: {slug}")
    return errors


def check_freshness(workspace: Path, root: Path) -> dict[str, Any]:
    state = load_state(workspace)
    changed_caps: list[dict[str, Any]] = []
    for slug, record in (state.get("capabilities") or {}).items():
        cap_changes = []
        for ev in record.get("evidence", []):
            module = str(ev.get("module", "."))
            rel = str(ev.get("path", ""))
            resolved = resolve_evidence_path(root, module, rel)
            if resolved is None:
                cap_changes.append({"id": ev.get("id"), "reason": "file-missing", "path": rel})
                continue
            current_file_fp = file_fingerprint(resolved)
            if ev.get("file_fingerprint") and current_file_fp != ev["file_fingerprint"]:
                cap_changes.append(
                    {"id": ev.get("id"), "reason": "file-changed", "path": rel}
                )
            lines = ev.get("lines") or []
            if ev.get("fingerprint") and len(lines) == 2:
                current_loc = excerpt_fingerprint(
                    read_lines(resolved), int(lines[0]), int(lines[1])
                )
                if current_loc != ev["fingerprint"]:
                    cap_changes.append(
                        {"id": ev.get("id"), "reason": "locator-changed", "path": rel}
                    )
        if cap_changes:
            changed_caps.append({"capability": slug, "evidence": cap_changes})
    return {"changed": changed_caps, "state": state}


def git_changed_files(root: Path, base: Optional[str]) -> list[str]:
    args = ["git", "diff", "--name-only"]
    if base:
        args.append(base)
    try:
        out = subprocess.run(
            args, cwd=str(root), capture_output=True, text=True, check=False, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    files = [line.strip() for line in out.stdout.splitlines() if line.strip()]
    # Include uncommitted untracked files as candidates.
    try:
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=str(root),
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        files.extend(line.strip() for line in untracked.stdout.splitlines() if line.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(set(files))


def plan_update(workspace: Path, root: Path, base: Optional[str] = None) -> dict[str, Any]:
    freshness = check_freshness(workspace, root)
    git_files = set(git_changed_files(root, base))
    affected: list[dict[str, Any]] = []
    for item in freshness["changed"]:
        record = freshness["state"].get("capabilities", {}).get(item["capability"], {})
        files = {str(ev.get("path")) for ev in record.get("evidence", [])}
        item["git_confirmed"] = not git_files or bool(files & git_files)
        affected.append(item)
    return {
        "base": base,
        "git_changed_files": sorted(git_files),
        "affected_capabilities": affected,
        "next_action": "reanalyze affected capabilities and run init-state" if affected else "none",
    }


def enqueue_plan(workspace: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Put affected capabilities back in progress and mark them needs-review."""
    progress = load_progress(workspace)
    if progress is None:
        raise ValueError("progress.json missing")
    state = load_state(workspace)
    enqueued: list[str] = []
    for item in plan.get("affected_capabilities", []):
        slug = item.get("capability")
        if not slug:
            continue
        progress["done"] = [s for s in progress.get("done", []) if s != slug]
        progress["blocked"] = [
            b for b in progress.get("blocked", []) if not isinstance(b, dict) or b.get("slug") != slug
        ]
        active = {x.get("slug") for x in progress.get("in_progress", []) if isinstance(x, dict)}
        if slug not in active and slug not in progress.get("queue", []):
            progress.setdefault("queue", []).append(slug)
        if slug in (state.get("capabilities") or {}):
            state["capabilities"][slug]["freshness"] = "needs-review"
            state["capabilities"][slug]["freshness_note"] = "affected evidence changed; queued for reanalysis"
        enqueued.append(slug)
    save_progress(workspace, progress)
    write_json(state_path(workspace), state)
    plan["enqueued"] = enqueued
    return plan
