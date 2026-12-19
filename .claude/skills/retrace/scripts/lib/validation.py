"""Deterministic structural and evidence validation for retrace workspaces."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from .codegraph import require_codegraph
from .core import excerpt_fingerprint, file_fingerprint, load_json, read_lines
from .locators import LocatorError, resolve_evidence_path, resolve_locator
from .model import (
    BINDING_STATUSES,
    FAILURE_CATEGORIES,
    REQUIRED_FILES,
    REQUIREMENT_STATUSES,
    REQUIREMENT_TYPES,
    SCHEMA_STATE,
    capability_files,
    parse_capability,
    parse_id_list,
)
from .workspace import (
    load_progress,
    load_state,
    progress_path,
    resolve_capability_evidence,
    state_path,
    validate_progress,
)

FINDING_HEADING_RE = re.compile(r"^###\s+(F-\d+)\b", re.MULTILINE)
FINDING_REF_RE = re.compile(r"\bF-\d+\b")
E_RE = re.compile(r"^E-\d+$")
R_RE = re.compile(r"^R\d+$")
REQ_RE = re.compile(r"^(FR|NFR|INV)-\d+$")
AC_RE = re.compile(r"^AC-\d+$")
R_REF_RE = re.compile(r"\bR\d+\b")
REQ_REF_RE = re.compile(r"\b(?:FR|NFR|INV)-\d+\b")
AC_REF_RE = re.compile(r"\bAC-\d+\b")


def _ids(value: str, pattern: re.Pattern[str]) -> list[str]:
    return [m for m in parse_id_list(value) if pattern.match(m)]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _markdown_files(workspace: Path, capability: Optional[str] = None) -> list[Path]:
    if capability:
        cap = workspace / "capabilities" / f"{capability}.md"
        return [cap] if cap.is_file() else []
    files = [workspace / name for name in REQUIRED_FILES if name.endswith(".md")]
    files += capability_files(workspace)
    return files


def _validate_failures(
    page: dict[str, Any], ev_ids: set[str], label: str, errors: list[str]
) -> None:
    rows = page["failures"]
    if not rows:
        return
    if len(rows) != len(FAILURE_CATEGORIES):
        errors.append(
            f"{label}: failure table must have exactly {len(FAILURE_CATEGORIES)} rows "
            f"(found {len(rows)})"
        )
    categories = [row.get("category", "").strip() for row in rows]
    if categories != list(FAILURE_CATEGORIES):
        missing = [c for c in FAILURE_CATEGORIES if c not in categories]
        extra = [c for c in categories if c not in FAILURE_CATEGORIES]
        detail = []
        if missing:
            detail.append("missing: " + "; ".join(missing))
        if extra:
            detail.append("unexpected: " + "; ".join(extra))
        if not missing and not extra:
            detail.append("wrong order")
        errors.append(f"{label}: failure table categories invalid ({'; '.join(detail)})")
    for row in rows:
        cat = row.get("category", "")
        outcome = row.get("outcome", "").strip()
        evidence = row.get("evidence", "").strip()
        low = outcome.lower()
        if low.startswith("verified"):
            cited = _ids(evidence, E_RE)
            if not cited:
                errors.append(f"{label}: failure '{cat}' Verified without an E-nn")
            for ref in cited:
                if ref not in ev_ids:
                    errors.append(f"{label}: failure '{cat}' cites undefined {ref}")
        elif low.startswith("unknown"):
            if not FINDING_REF_RE.search(evidence):
                errors.append(f"{label}: failure '{cat}' Unknown without an F-nn")
        elif low.startswith("not applicable"):
            reason = re.split(r"[—:-]", outcome, maxsplit=1)
            rest = reason[1].strip() if len(reason) > 1 else ""
            if not rest and not evidence:
                errors.append(f"{label}: failure '{cat}' Not applicable without a reason")
        else:
            errors.append(
                f"{label}: failure '{cat}' outcome must start with Verified, "
                "Not applicable or Unknown"
            )


def _validate_capability(
    workspace: Path,
    root: Path,
    path: Path,
    errors: list[str],
    warnings: list[str],
    definitions: dict[str, set[str]],
) -> None:
    page = parse_capability(path)
    label = path.name
    errors.extend(page["errors"])
    slug = page["slug"]

    ev_ids: set[str] = set()
    for row in page["evidence"]:
        ev_id = row.get("id", "")
        if not E_RE.match(ev_id):
            errors.append(f"{label}: invalid evidence id {ev_id!r}")
            continue
        if ev_id in ev_ids:
            errors.append(f"{label}: duplicate evidence id {ev_id}")
        ev_ids.add(ev_id)
        try:
            resolve_locator(
                root,
                row.get("module") or ".",
                row.get("path", ""),
                row.get("kind", ""),
                row.get("locator", ""),
            )
        except LocatorError as exc:
            errors.append(f"{label} {ev_id}: {exc}")

    rule_ids = _validate_rules(page, ev_ids, label, errors)
    _validate_failures(page, ev_ids, label, errors)
    _validate_requirements(page, rule_ids, ev_ids, label, errors, definitions)

    # Metadata errors from malformed blocks are already captured.
    _ = slug


def _validate_rules(
    page: dict[str, Any], ev_ids: set[str], label: str, errors: list[str]
) -> set[str]:
    rule_ids: set[str] = set()
    for row in page["rules"]:
        rid = row.get("id", "")
        if not R_RE.match(rid):
            errors.append(f"{label}: invalid rule id {rid!r}")
            continue
        if rid in rule_ids:
            errors.append(f"{label}: duplicate rule id {rid}")
        rule_ids.add(rid)
        cited_e = _ids(row.get("evidence", ""), E_RE)
        if not cited_e:
            errors.append(f"{label}: rule {rid} has no E-nn evidence")
        for ref in cited_e:
            if ref not in ev_ids:
                errors.append(f"{label}: rule {rid} cites undefined {ref}")
    return rule_ids


def _validate_requirements(
    page: dict[str, Any],
    rule_ids: set[str],
    ev_ids: set[str],
    label: str,
    errors: list[str],
    definitions: dict[str, set[str]],
) -> None:
    reqs = page["requirements"]
    acs = page["criteria"]

    ac_rows: dict[str, dict[str, str]] = {}
    for row in acs:
        aid = row.get("id", "")
        if not AC_RE.match(aid):
            errors.append(f"{label}: invalid acceptance-criterion id {aid!r}")
            continue
        if aid in definitions["ac"]:
            errors.append(f"{label}: duplicate AC id {aid}")
        if aid in ac_rows:
            errors.append(f"{label}: duplicate AC id {aid}")
        ac_rows[aid] = row
        if not row.get("criterion", "").strip():
            errors.append(f"{label}: {aid} has empty criterion")

    req_ids: dict[str, dict[str, str]] = {}
    ac_owner: dict[str, str] = {}
    for row in reqs:
        rid = row.get("id", "")
        match = REQ_RE.match(rid)
        if not match:
            errors.append(f"{label}: invalid requirement id {rid!r}")
            continue
        if rid in definitions["req"]:
            errors.append(f"{label}: duplicate requirement id {rid}")
        definitions["req"].add(rid)
        req_ids[rid] = row
        rtype = row.get("type", "")
        if rtype not in REQUIREMENT_TYPES:
            errors.append(f"{label}: {rid} type must be one of {', '.join(REQUIREMENT_TYPES)}")
        elif rtype != match.group(1):
            errors.append(f"{label}: {rid} id prefix does not match type {rtype}")
        status = row.get("status", "")
        if status not in REQUIREMENT_STATUSES:
            errors.append(
                f"{label}: {rid} has invalid status {status!r} "
                f"(allowed: {', '.join(REQUIREMENT_STATUSES)})"
            )
        cited_rules = _ids(row.get("rules", ""), R_REF_RE)
        if not cited_rules:
            errors.append(f"{label}: {rid} has no R# rule reference")
        for ref in cited_rules:
            if ref not in rule_ids:
                errors.append(f"{label}: {rid} references undefined rule {ref}")
        if not row.get("requirement", "").strip():
            errors.append(f"{label}: {rid} has empty requirement text")
        cited_acs = _ids(row.get("criteria", ""), AC_REF_RE)
        if not cited_acs:
            errors.append(f"{label}: {rid} has no AC-nn criterion")
        for aid in cited_acs:
            if aid not in ac_rows:
                errors.append(f"{label}: {rid} references undefined criterion {aid}")
            elif aid in ac_owner:
                errors.append(f"{label}: {aid} is referenced by both {ac_owner[aid]} and {rid}")
            else:
                ac_owner[aid] = rid
        basis = row.get("basis", "")
        if status in BINDING_STATUSES:
            if not basis.strip():
                errors.append(f"{label}: binding {rid} ({status}) needs a basis")
            row_text = " ".join(
                [
                    row.get("requirement", ""),
                    basis,
                    " ".join(
                        ac_rows.get(a, {}).get("criterion", "") for a in cited_acs
                    ),
                ]
            )
            if FINDING_REF_RE.search(row_text):
                errors.append(
                    f"{label}: binding {rid} ({status}) depends on an unresolved F-nn"
                )
        if status == "open" and not FINDING_REF_RE.search(basis):
            errors.append(f"{label}: open {rid} must cite an F-nn in its basis")

    for aid, row in ac_rows.items():
        if aid in definitions["ac"]:
            errors.append(f"{label}: duplicate AC id {aid}")
        definitions["ac"].add(aid)
        owner = row.get("requirement", "")
        if owner not in req_ids:
            errors.append(f"{label}: {aid} references undefined requirement {owner}")
            continue
        if ac_owner.get(aid) != owner:
            errors.append(
                f"{label}: {aid} is owned by {owner} but that requirement does not list it"
            )

    for rid, row in req_ids.items():
        listed = set(_ids(row.get("criteria", ""), AC_REF_RE))
        owned = {aid for aid, owner in ac_owner.items() if owner == rid}
        extra = listed - owned
        missing = owned - listed
        if extra:
            errors.append(f"{label}: {rid} lists undefined criteria {', '.join(sorted(extra))}")
        if missing:
            errors.append(f"{label}: {rid} does not list owned criteria {', '.join(sorted(missing))}")
        _ = ev_ids


def _validate_findings(
    workspace: Path, capability: Optional[str], errors: list[str], definitions: dict[str, Any]
) -> None:
    findings_path = workspace / "findings.md"
    if findings_path.is_file():
        text = _read(findings_path)
        defined = FINDING_HEADING_RE.findall(text)
        seen: set[str] = set()
        for fid in defined:
            if fid in seen:
                errors.append(f"findings.md: duplicate finding heading {fid}")
            seen.add(fid)
        definitions["findings"] = seen
    elif not capability:
        errors.append("missing findings.md")
    for path in _markdown_files(workspace, capability):
        if not path.is_file():
            continue
        text = _read(path)
        label = path.name if path.parent.name != "capabilities" else f"capabilities/{path.name}"
        refs = set(FINDING_REF_RE.findall(text))
        dangling = sorted(refs - definitions["findings"])
        if dangling:
            errors.append(f"{label}: undefined finding(s): {', '.join(dangling)}")
        if not capability:
            for ref in sorted(set(REQ_REF_RE.findall(text)) - definitions["req"]):
                errors.append(f"{label}: undefined requirement id {ref}")
            for ref in sorted(set(AC_REF_RE.findall(text)) - definitions["ac"]):
                errors.append(f"{label}: undefined acceptance-criterion id {ref}")


def _validate_state(
    workspace: Path,
    root: Path,
    capability: Optional[str],
    errors: list[str],
    warnings: list[str],
) -> None:
    state = load_json(state_path(workspace), None)
    if not isinstance(state, dict):
        errors.append("missing or unreadable .retrace-state.json (run init-state)")
        return
    if state.get("schema") != SCHEMA_STATE:
        errors.append(f"state manifest schema must be {SCHEMA_STATE} (found {state.get('schema')!r})")
    workspace_meta = state.get("workspace")
    if not isinstance(workspace_meta, dict):
        errors.append("state.workspace object missing")
    else:
        if workspace_meta.get("mode") not in ("quick", "feature", "full"):
            errors.append("state.workspace.mode must be quick, feature or full")
        if workspace_meta.get("coverage") not in ("complete", "partial"):
            errors.append("state.workspace.coverage must be complete or partial")
    caps = state.get("capabilities")
    if not isinstance(caps, dict):
        errors.append("state.capabilities object missing")
        return

    pages = capability_files(workspace)
    if capability:
        pages = [p for p in pages if p.stem == capability]
    for path in pages:
        page = parse_capability(path)
        slug = page["slug"]
        record = caps.get(slug)
        if not isinstance(record, dict):
            errors.append(f"{slug}: missing from state manifest (run init-state)")
            continue
        freshness = record.get("freshness")
        if freshness not in ("current", "needs-review"):
            errors.append(f"{slug}: state freshness must be current or needs-review")
        if page["errors"]:
            continue
        expected, ev_errors = resolve_capability_evidence(root, page)
        if ev_errors:
            continue
        recorded = record.get("evidence") or []
        if recorded != expected:
            errors.append(f"{slug}: state evidence baseline differs from page (run init-state)")
        for ev in recorded:
            if not isinstance(ev, dict):
                continue
            module = str(ev.get("module", "."))
            rel = str(ev.get("path", ""))
            resolved = resolve_evidence_path(root, module, rel)
            if resolved is None:
                errors.append(f"{slug}: state evidence file missing: {rel}")
                continue
            changed = file_fingerprint(resolved) != ev.get("file_fingerprint")
            lines = ev.get("lines") or []
            if not changed and len(lines) == 2:
                changed = (
                    excerpt_fingerprint(read_lines(resolved), int(lines[0]), int(lines[1]))
                    != ev.get("fingerprint")
                )
            if changed:
                msg = f"{slug}: evidence changed since baseline: {rel} ({ev.get('id')})"
                if freshness == "current":
                    errors.append(msg + " (freshness still current)")
                else:
                    warnings.append(msg)

    for slug, record in caps.items():
        if not (workspace / "capabilities" / f"{slug}.md").is_file() and not capability:
            errors.append(f"state capability has no page: {slug}")


def validate_workspace(
    workspace: Path,
    root: Path,
    capability: Optional[str] = None,
) -> tuple[int, list[str], list[str]]:
    require_codegraph(root)
    errors: list[str] = []
    warnings: list[str] = []

    if not workspace.is_dir():
        return 1, [f"workspace directory not found: {workspace}"], warnings

    if capability:
        cap_path = workspace / "capabilities" / f"{capability}.md"
        if not cap_path.is_file():
            return 1, [f"capability page not found: capabilities/{capability}.md"], warnings
    else:
        for name in REQUIRED_FILES:
            if not (workspace / name).is_file():
                errors.append(f"missing {name}")
        if not (workspace / "capabilities").is_dir():
            errors.append("missing capabilities/ directory")

    definitions: dict[str, Any] = {"findings": set(), "req": set(), "ac": set()}
    caps = capability_files(workspace)
    if capability:
        caps = [p for p in caps if p.stem == capability]
    for path in caps:
        _validate_capability(workspace, root, path, errors, warnings, definitions)

    _validate_findings(workspace, capability, errors, definitions)
    _validate_state(workspace, root, capability, errors, warnings)

    if not capability:
        pdata = load_progress(workspace)
        if pdata is None:
            if not progress_path(workspace).is_file():
                errors.append("missing progress.json")
        else:
            errors.extend(validate_progress(pdata, workspace))

    # Stable, de-duplicated report.
    errors = list(dict.fromkeys(errors))
    warnings = list(dict.fromkeys(warnings))
    return (1 if errors else 0), errors, warnings
