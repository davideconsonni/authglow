#!/usr/bin/env python3
"""Deterministic workspace operations for the retrace skill."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.core import (  # noqa: E402
    excerpt_fingerprint,
    file_fingerprint,
    load_json,
    parse_line_range,
    read_lines,
    write_json,
)
from lib.codegraph import CodeGraphError, require_codegraph  # noqa: E402
from lib.model import capability_files, parse_capability  # noqa: E402
from lib.receipt import validate_receipt_bytes  # noqa: E402
from lib.render import render_workspace  # noqa: E402
from lib.workspace import (  # noqa: E402
    IDS_NAME,
    claim,
    complete,
    enqueue_plan,
    fail,
    init_progress,
    init_state,
    load_progress,
    plan_update,
)

ID_PREFIX = {"FR": "FR", "NFR": "NFR", "INV": "INV", "AC": "AC", "F": "F", "R": "R"}


def cmd_fingerprint(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.is_file():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        return 1
    data: dict[str, Any] = {"path": str(path), "file_fingerprint": file_fingerprint(path)}
    if args.lines:
        rng = parse_line_range(args.lines)
        lines = read_lines(path)
        if not rng or rng[0] < 1 or rng[1] < rng[0]:
            print("ERROR: invalid line range", file=sys.stderr)
            return 1
        data["lines"] = rng
        data["fingerprint"] = excerpt_fingerprint(lines, rng[0], rng[1])
        data["note"] = "canonical excerpt: LF-joined lines, no trailing newline"
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_init_workspace(args: argparse.Namespace) -> int:
    workspace = Path(args.out)
    if not workspace.is_absolute() and args.root:
        root = Path(args.root).resolve()
        workspace = (root / workspace).resolve()
    else:
        workspace = workspace.resolve()
    root = Path(args.root).resolve() if args.root else Path.cwd().resolve()
    require_codegraph(root)
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "capabilities").mkdir(exist_ok=True)
    queue = [s.strip() for s in args.queue.split(",") if s.strip()] if args.queue else []
    if args.scope and not queue:
        queue = [re.sub(r"[^a-z0-9]+", "-", args.scope.lower()).strip("-") or "capability"]
    if not (workspace / "progress.json").exists() or args.force:
        init_progress(workspace, args.mode, args.scope or "", queue)
    _state, state_errors = init_state(
        workspace,
        root,
        mode=args.mode,
        coverage="partial",
        scope=args.scope or "",
    )
    render_workspace(workspace, root)
    result = {"workspace": str(workspace), "mode": args.mode, "queue": queue, "state_errors": state_errors}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if state_errors else 0


def cmd_init_state(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    root = Path(args.root).resolve()
    require_codegraph(root)
    _state, errors = init_state(
        workspace,
        root,
        capability=args.capability,
        mode=args.mode,
        coverage=args.coverage,
        scope=args.scope,
    )
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    print(
        json.dumps(
            {
                "ok": not errors,
                "workspace": str(workspace),
                "capabilities": sorted((load_json(workspace / ".retrace-state.json", {}) or {}).get("capabilities", {}).keys()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if errors else 0


def cmd_progress(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    try:
        if args.action == "status":
            data = load_progress(workspace)
            if data is None:
                raise ValueError("progress.json missing")
        elif args.action == "claim":
            data = claim(workspace, args.slug)
        elif args.action == "done":
            if not args.slug:
                raise ValueError("done requires a capability slug")
            data = complete(workspace, args.slug)
        elif args.action == "fail":
            if not args.slug:
                raise ValueError("fail requires a capability slug")
            data = fail(workspace, args.slug, args.reason or "unspecified")
        else:
            raise ValueError(f"unknown action: {args.action}")
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_plan_update(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    root = Path(args.root).resolve()
    require_codegraph(root)
    result = plan_update(workspace, root, args.base)
    if args.enqueue:
        try:
            result = enqueue_plan(workspace, result)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _existing_max(workspace: Path, kind: str, capability: Optional[str]) -> int:
    best = 0
    if kind == "R" and capability:
        path = workspace / "capabilities" / f"{capability}.md"
        texts = [path.read_text(encoding="utf-8")] if path.is_file() else []
        rx = re.compile(r"\bR(\d+)\b")
    elif kind in ("FR", "NFR", "INV", "AC", "F"):
        texts = []
        for path in list(workspace.glob("*.md")) + capability_files(workspace):
            try:
                texts.append(path.read_text(encoding="utf-8"))
            except OSError:
                pass
        rx = re.compile(rf"\b{kind}-(\d+)\b")
    else:
        return 0
    for text in texts:
        for match in rx.findall(text):
            best = max(best, int(match))
    return best


def cmd_ids(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    ledger_path = workspace / IDS_NAME
    ledger = load_json(ledger_path, {}) or {}
    if args.action != "reserve":
        print("ERROR: supported action: reserve", file=sys.stderr)
        return 1
    kind = args.kind.upper()
    if kind not in ID_PREFIX:
        print(f"ERROR: unsupported id kind: {kind}", file=sys.stderr)
        return 1
    if kind == "R" and not args.capability:
        print("ERROR: R ids require --capability", file=sys.stderr)
        return 1
    key = f"R:{args.capability}" if kind == "R" else kind
    count = max(1, args.count)
    floor = _existing_max(workspace, kind, args.capability)
    start = max(int(ledger.get(key, 0)), floor) + 1
    ledger[key] = start + count - 1
    write_json(ledger_path, ledger)
    if kind == "R":
        ids = [f"R{n}" for n in range(start, start + count)]
    else:
        ids = [f"{kind}-{n:02d}" for n in range(start, start + count)]
    print(json.dumps({"ids": ids}, ensure_ascii=False, indent=2))
    return 0


def cmd_receipt_check(args: argparse.Namespace) -> int:
    path = Path(args.file)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        print(f"ERROR: cannot read receipt: {exc}", file=sys.stderr)
        return 1
    errors = validate_receipt_bytes(raw, args.max_bytes)
    print(
        json.dumps(
            {"ok": not errors, "bytes": len(raw), "max_bytes": args.max_bytes, "errors": errors},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if errors else 0


def cmd_render(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    root = Path(args.root).resolve()
    require_codegraph(root)
    result = render_workspace(workspace, root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_digest(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    pages = []
    for path in capability_files(workspace):
        if args.capability and path.stem != args.capability:
            continue
        page = parse_capability(path)
        meta = page["meta"]
        pages.append(
            {
                "slug": page["slug"],
                "title": meta.get("title", ""),
                "actor": meta.get("actor", ""),
                "modules": meta.get("modules", []),
                "surfaces": meta.get("surfaces", []),
                "evidence_count": len(page["evidence"]),
                "rules": len(page["rules"]),
                "requirements": [
                    {"id": r.get("id"), "status": r.get("status"), "type": r.get("type")}
                    for r in page["requirements"]
                ],
                "criteria": [c.get("id") for c in page["criteria"]],
            }
        )
    print(json.dumps({"capabilities": pages}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("fingerprint", help="Canonical file or excerpt fingerprint")
    p.add_argument("path")
    p.add_argument("--lines", help="1-based inclusive range START:END")
    p.set_defaults(func=cmd_fingerprint)

    p = sub.add_parser("init-workspace", help="Create a workspace and progress queue")
    p.add_argument("workspace", nargs="?", help=argparse.SUPPRESS)
    p.add_argument("--out", required=True)
    p.add_argument("--root", default=".")
    p.add_argument("--mode", choices=["quick", "feature", "full"], default="feature")
    p.add_argument("--scope", default="")
    p.add_argument("--queue", default="")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init_workspace)

    p = sub.add_parser("init-state", help="Resolve evidence and write fingerprint baseline")
    p.add_argument("workspace")
    p.add_argument("--root", default=".")
    p.add_argument("--capability")
    p.add_argument("--mode", choices=["quick", "feature", "full"])
    p.add_argument("--coverage", choices=["complete", "partial"])
    p.add_argument("--scope")
    p.set_defaults(func=cmd_init_state)

    p = sub.add_parser("progress", help="Inspect or advance the resumable queue")
    p.add_argument("workspace")
    p.add_argument("action", choices=["status", "claim", "done", "fail"])
    p.add_argument("slug", nargs="?")
    p.add_argument("--reason", default="")
    p.set_defaults(func=cmd_progress)

    p = sub.add_parser("plan-update", help="Find capabilities touched since the baseline")
    p.add_argument("workspace")
    p.add_argument("--root", default=".")
    p.add_argument("--base", help="Optional git base ref for diff confirmation")
    p.add_argument("--enqueue", action="store_true", help="Queue affected capabilities and mark needs-review")
    p.set_defaults(func=cmd_plan_update)

    p = sub.add_parser("ids", help="Reserve stable global or per-capability ids")
    p.add_argument("workspace")
    p.add_argument("action", choices=["reserve"])
    p.add_argument("--kind", required=True)
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--capability")
    p.set_defaults(func=cmd_ids)

    p = sub.add_parser("receipt-check", help="Validate a bounded batch receipt")
    p.add_argument("file")
    p.add_argument("--max-bytes", type=int, default=2048)
    p.set_defaults(func=cmd_receipt_check)

    p = sub.add_parser("render", help="Regenerate shared views and map.html")
    p.add_argument("workspace")
    p.add_argument("--root", default=".")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("digest", help="Print compact capability metadata for orchestration")
    p.add_argument("workspace")
    p.add_argument("--capability")
    p.set_defaults(func=cmd_digest)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except CodeGraphError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
