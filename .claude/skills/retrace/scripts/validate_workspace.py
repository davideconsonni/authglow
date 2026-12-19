#!/usr/bin/env python3
"""Validate a retrace workspace: structure, evidence, ids, findings and state."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.codegraph import CodeGraphError, require_codegraph  # noqa: E402
from lib.validation import validate_workspace  # noqa: E402


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", nargs="?", default="docs/retrace")
    parser.add_argument("--root", default=".", help="Project root for evidence paths")
    parser.add_argument("--capability", help="Validate one capability page only")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        require_codegraph(root)
    except CodeGraphError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    code, errors, warnings = validate_workspace(
        Path(args.workspace).resolve(), root, args.capability
    )
    if args.json:
        print(
            json.dumps(
                {
                    "ok": code == 0,
                    "workspace": args.workspace,
                    "root": args.root,
                    "errors": errors,
                    "warnings": warnings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            f"retrace workspace: {args.workspace} — {len(errors)} error(s), {len(warnings)} warning(s)"
        )
        for item in errors:
            print(f"ERROR: {item}")
        for item in warnings:
            print(f"WARN: {item}")
        if code == 0:
            print("OK: retrace validation passed")
    return code


if __name__ == "__main__":
    sys.exit(main())
