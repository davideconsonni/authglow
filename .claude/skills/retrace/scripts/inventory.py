#!/usr/bin/env python3
"""Build a compact, deterministic, language-agnostic surface inventory.

The core knows only manifests, shebang entrypoints and file conventions. Routes,
CLI commands, jobs and framework entrypoints are detected by declarative JSON
packs under scripts/packs (plus optional project-local .retrace/packs) and merged
with CodeGraph route nodes when the required index is present. CodeGraph is a
mandatory prerequisite: the script stops when the CLI/index is missing or stale,
and auto-runs ``codegraph init`` only when the CLI exists but the repo is not yet
initialized. Uses ripgrep when available and a stdlib fallback otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.codegraph import CodeGraphError, all_routes, require_codegraph  # noqa: E402
from lib.core import write_json  # noqa: E402
from lib.model import SCHEMA_INVENTORY  # noqa: E402

PACKS_DIR = SCRIPT_DIR / "packs"
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "target",
    "__pycache__", ".venv", "venv", ".next", ".nuxt", "coverage", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".codegraph", ".idea", ".vscode",
}


def read_text_quiet(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def load_packs(root: Optional[Path] = None, extra: Optional[list[str]] = None) -> list[dict[str, Any]]:
    paths: list[Path] = sorted(PACKS_DIR.glob("*.json"))
    if root is not None:
        paths.extend(sorted((root / ".retrace" / "packs").glob("*.json")))
    for item in extra or []:
        candidate = Path(item)
        if candidate.is_dir():
            paths.extend(sorted(candidate.glob("*.json")))
        elif candidate.is_file():
            paths.append(candidate)
    packs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"cannot load pack {path}: {exc}") from exc
        if not isinstance(data, dict) or data.get("schema") != 1 or not data.get("id"):
            raise ValueError(f"invalid pack schema in {path}")
        pack_id = str(data["id"])
        if pack_id in seen:
            continue
        seen.add(pack_id)
        data["_source"] = str(path)
        packs.append(data)
    return sorted(packs, key=lambda p: (p["id"] != "generic", p["id"]))


def _walk_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            try:
                if p.stat().st_size > 2_000_000:
                    continue
            except OSError:
                continue
            files.append(p)
    return files


def _rg_files(root: Path) -> Optional[list[str]]:
    rg = shutil.which("rg")
    if not rg:
        return None
    cmd = [rg, "--files", "--hidden"]
    for d in SKIP_DIRS:
        cmd += ["-g", f"!{d}/**", "-g", f"!**/{d}/**"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode not in (0, 1):
        return None
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _rg_matches(root: Path, pattern: str) -> Optional[list[tuple[str, int, str]]]:
    rg = shutil.which("rg")
    if not rg:
        return None
    cmd = [rg, "--no-heading", "--with-filename", "--line-number", "--no-messages"]
    for d in SKIP_DIRS:
        cmd += ["-g", f"!{d}/**", "-g", f"!**/{d}/**"]
    cmd += ["-e", pattern, "."]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode not in (0, 1):
        return None
    matches: list[tuple[str, int, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        path, num, text = parts
        path = path.replace("\\", "/")
        if path.startswith("./"):
            path = path[2:]
        try:
            matches.append((path, int(num), text))
        except ValueError:
            continue
    return matches


def _fallback_matches(root: Path, files: list[Path], pattern: str) -> list[tuple[str, int, str]]:
    compiled = re.compile(pattern)
    matches: list[tuple[str, int, str]] = []
    for path in files:
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        for idx, line in enumerate(text.splitlines(), 1):
            if compiled.search(line):
                matches.append((rel, idx, line))
    return matches


def _format(template: str, groups: tuple[Any, ...], upper: list[int], path: str) -> str:
    values = ["" if g is None else str(g) for g in groups]
    for idx in upper:
        if 0 <= int(idx) < len(values):
            values[int(idx)] = values[int(idx)].upper()
    mapping = {str(i): v for i, v in enumerate(values)}
    mapping["path"] = path
    mapping["name"] = Path(path).name
    mapping["stem"] = Path(path).stem
    return re.sub(
        r"\{([A-Za-z0-9_]+)\}",
        lambda m: mapping.get(m.group(1), ""),
        template,
    ).strip()


def _surface_value(spec: dict[str, Any], line: str, path: str) -> str:
    for rule in spec.get("extract") or []:
        match = re.search(rule["regex"], line)
        if match:
            template = rule.get("template", "{0}" if match.groups() else "{0}")
            return _format(template, match.groups(), rule.get("upper", []), path)
    fallback = spec.get("fallback", "line")
    if fallback == "none":
        return ""
    return line.strip()[:120]


def _module_for(path: str, modules: list[str]) -> str:
    best = "."
    for module in modules:
        if module == ".":
            continue
        prefix = module.rstrip("/") + "/"
        if path.startswith(prefix) and len(module) > len(best):
            best = module
    return best


def _within(path: str, folder: str) -> bool:
    if folder in (".", ""):
        return True
    prefix = folder.rstrip("/") + "/"
    return path == folder or path.startswith(prefix)


def _extension_allowed(path: str, spec: dict[str, Any], pack: dict[str, Any]) -> bool:
    exts = spec.get("extensions")
    if exts is None:
        exts = (pack.get("when") or {}).get("extensions", ["*"])
    if "*" in exts:
        return True
    return Path(path).suffix.lower() in {str(e).lower() for e in exts}


def _manifest_names(packs: list[dict[str, Any]]) -> list[str]:
    names: set[str] = set()
    for pack in packs:
        names.update(str(x) for x in pack.get("manifests", []))
        names.update(str(x) for x in (pack.get("when") or {}).get("manifests", []))
    return sorted(names)


def _is_manifest(name: str, manifests: Iterable[str]) -> bool:
    for item in manifests:
        if item.startswith(".") and name.endswith(item):
            return True
        if name == item:
            return True
    return False


def build_inventory(
    root: Path,
    extra_packs: Optional[list[str]] = None,
) -> dict[str, Any]:
    root = root.resolve()
    cg_status = require_codegraph(root)
    packs = load_packs(root, extra_packs)
    manifest_names = _manifest_names(packs)
    rg_files = _rg_files(root)
    if rg_files is not None:
        all_files = [root / p for p in rg_files if (root / p).is_file()]
    else:
        all_files = _walk_files(root)

    rel_files = sorted({p.relative_to(root).as_posix() for p in all_files})
    manifests = [
        {"path": f, "kind": Path(f).name}
        for f in rel_files
        if _is_manifest(Path(f).name, manifest_names)
    ]

    module_set = {"."}
    for item in manifests:
        parent = Path(item["path"]).parent.as_posix()
        if parent != ".":
            module_set.add(parent)
    if len(module_set) == 1:
        for path in rel_files:
            if "/" in path:
                top = path.split("/", 1)[0]
                module_set.add(top)
    modules = sorted(module_set)

    surfaces: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, int, str], dict[str, Any]] = {}

    def add(kind: str, path: str, line: int, value: str, source: str = "pack") -> None:
        if not value:
            return
        key = (kind, path, line, value)
        existing = seen.get(key)
        if existing is not None:
            sources = existing.setdefault("sources", [existing.get("source", source)])
            if source not in sources:
                sources.append(source)
                existing["sources"] = sorted(sources)
            return
        record = {
            "kind": kind,
            "module": _module_for(path, modules),
            "path": path,
            "line": line,
            "value": value,
            "source": source,
            "sources": [source],
        }
        seen[key] = record
        surfaces.append(record)

    codegraph_routes_added = 0
    for node in all_routes(root):
        node_path = str(node.get("filePath") or "").replace("\\", "/")
        node_value = str(node.get("name") or "").strip()
        try:
            node_line = int(node.get("startLine") or 1)
        except (TypeError, ValueError):
            node_line = 1
        if not node_path or not node_value or not (root / node_path).is_file():
            continue
        before = len(surfaces)
        add("route", node_path, node_line, node_value, source="codegraph")
        if len(surfaces) > before:
            codegraph_routes_added += 1

    line_cache: dict[str, list[str]] = {}

    def file_lines(path: str) -> list[str]:
        if path not in line_cache:
            try:
                line_cache[path] = read_text_quiet(root / path).splitlines()
            except OSError:
                line_cache[path] = []
        return line_cache[path]

    for pack in packs:
        for spec in pack.get("surfaces", []):
            matches = _rg_matches(root, spec["match"])
            if matches is None:
                matches = _fallback_matches(root, all_files, spec["match"])
            path_rx = re.compile(spec["path_regex"]) if spec.get("path_regex") else None
            for path, line_no, text in matches:
                if not _extension_allowed(path, spec, pack):
                    continue
                if path_rx and not path_rx.search(path):
                    continue
                value = _surface_value(spec, text, path)
                next_extract = spec.get("next_line_extract")
                if next_extract:
                    nearby = file_lines(path)
                    start = line_no
                    end = min(len(nearby), line_no + int(next_extract.get("within", 5)))
                    for line in nearby[start:end]:
                        found = re.search(next_extract["regex"], line)
                        if found:
                            value = _format(
                                next_extract.get("template", "{0}"),
                                found.groups(),
                                next_extract.get("upper", []),
                                path,
                            )
                            break
                add(spec.get("kind", "surface"), path, line_no, value)

        for spec in pack.get("file_surfaces", []):
            rx = re.compile(spec["path_regex"])
            for path in rel_files:
                if not _extension_allowed(path, spec, pack):
                    continue
                match = rx.search(path)
                if not match:
                    continue
                value = _format(spec.get("value", "{path}"), match.groups(), [], path)
                add(spec.get("kind", "surface"), path, 1, value)

    # Manifest scripts and bins are CLI/entry surfaces in any JS-style workspace.
    for item in manifests:
        path = item["path"]
        if Path(path).name != "package.json":
            continue
        try:
            data = json.loads((root / path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        scripts = data.get("scripts")
        if isinstance(scripts, dict):
            for name, cmd in sorted(scripts.items()):
                add("cli", path, 1, f"npm script {name}: {str(cmd)[:100]}")
        bins = data.get("bin")
        if isinstance(bins, str):
            add("entrypoint", path, 1, f"bin {bins}")
        elif isinstance(bins, dict):
            for name, target in sorted(bins.items()):
                add("entrypoint", path, 1, f"bin {name} -> {target}")

    surfaces.sort(key=lambda s: (s["kind"], s["path"], s["line"], s["value"]))
    for idx, item in enumerate(surfaces, 1):
        item["id"] = f"S-{idx:04d}"

    counts: dict[str, int] = {}
    for item in surfaces:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1

    by_module: dict[str, dict[str, int]] = {}
    for item in surfaces:
        bucket = by_module.setdefault(item["module"], {})
        bucket[item["kind"]] = bucket.get(item["kind"], 0) + 1

    source_exts: set[str] = set()
    for pack in packs:
        ext_list = (pack.get("when") or {}).get("extensions", [])
        source_exts.update(str(e).lower() for e in ext_list if e != "*")
    source_files = [f for f in rel_files if Path(f).suffix.lower() in source_exts]

    if len(source_files) <= 300 and len(surfaces) <= 15 and len(modules) <= 3:
        size = "small"
    elif len(source_files) <= 5000:
        size = "medium"
    else:
        size = "large"
    delegate = len(source_files) > 300 or len(surfaces) > 15 or len(modules) > 3
    scale = {
        "size": size,
        "source_files": len(source_files),
        "total_files": len(rel_files),
        "surfaces": len(surfaces),
        "modules": len(modules),
        "delegate": delegate,
        "batch_size": 4 if delegate else 6,
        "max_capabilities_per_batch": 6,
    }

    samples = {kind: [] for kind in sorted(counts)}
    for item in surfaces:
        bucket = samples[item["kind"]]
        if len(bucket) < 5:
            bucket.append(
                {"id": item["id"], "value": item["value"], "path": item["path"], "line": item["line"]}
            )

    def detect_frameworks(
        module_manifest_items: list[dict[str, str]],
    ) -> tuple[list[str], list[str]]:
        framework_ids: set[str] = set()
        references: set[str] = set()
        for pack in packs:
            for rule in pack.get("frameworks", []) or []:
                wanted = [str(m) for m in rule.get("manifests", [])]
                if not wanted:
                    continue
                for item in module_manifest_items:
                    name = Path(item["path"]).name
                    if not _is_manifest(name, wanted):
                        continue
                    match = rule.get("match")
                    if match:
                        try:
                            text = read_text_quiet(root / item["path"])
                        except OSError:
                            continue
                        if not re.search(str(match), text):
                            continue
                    fid = str(rule["id"])
                    framework_ids.add(fid)
                    references.add(str(rule.get("reference") or f"{fid}.md"))
                    break
        return sorted(framework_ids), sorted(references)

    module_rows = []
    for module in modules:
        module_files = [f for f in rel_files if _within(f, module)]
        ext_counts: dict[str, int] = {}
        for f in module_files:
            ext = Path(f).suffix.lower() or "(none)"
            ext_counts[ext] = ext_counts.get(ext, 0) + 1
        module_manifest_items = [
            m for m in manifests if Path(m["path"]).parent.as_posix() == module
        ]
        module_manifests = [m["path"] for m in module_manifest_items]
        module_source = [f for f in source_files if _within(f, module)]
        applied = []
        applied_refs: set[str] = set()
        for pack in packs:
            when = pack.get("when") or {}
            exts = {str(e).lower() for e in when.get("extensions", []) if e != "*"}
            wanted_manifests = [str(m) for m in when.get("manifests", [])]
            ext_hit = any(Path(f).suffix.lower() in exts for f in module_source)
            manifest_hit = any(
                _is_manifest(Path(m).name, wanted_manifests) for m in module_manifests
            )
            if pack["id"] == "generic" or ext_hit or manifest_hit:
                applied.append(pack["id"])
                applied_refs.add(str(pack.get("reference") or f"{pack['id']}.md"))
        frameworks, framework_refs = detect_frameworks(module_manifest_items)
        applied_refs.update(framework_refs)
        module_rows.append(
            {
                "path": module,
                "source_files": len(module_source),
                "extensions": dict(sorted(ext_counts.items())),
                "manifests": module_manifests,
                "packs": applied,
                "frameworks": frameworks,
                "references": sorted(applied_refs),
                "surfaces": by_module.get(module, {}),
            }
        )

    all_frameworks = sorted({fw for row in module_rows for fw in row["frameworks"]})
    all_references = sorted({ref for row in module_rows for ref in row["references"]})
    summary = {
        "schema": SCHEMA_INVENTORY,
        "root": str(root),
        "scale": scale,
        "counts": counts,
        "frameworks": all_frameworks,
        "references": all_references,
        "modules": module_rows,
        "samples": samples,
        "tools": {
            "ripgrep": bool(shutil.which("rg")),
            "codegraph_index": True,
            "codegraph_used": True,
            "codegraph": {
                "version": cg_status.get("version"),
                "auto_initialized": bool(cg_status.get("auto_initialized")),
                "last_indexed": cg_status.get("lastIndexed"),
                "languages": cg_status.get("languages", []),
                "file_count": cg_status.get("fileCount"),
                "node_count": cg_status.get("nodeCount"),
                "edge_count": cg_status.get("edgeCount"),
                "index_state": (cg_status.get("index") or {}).get("state"),
                "routes_added": codegraph_routes_added,
            },
            "packs": [p["id"] for p in packs],
        },
    }
    return {
        "schema": SCHEMA_INVENTORY,
        "root": str(root),
        "modules": module_rows,
        "manifests": manifests,
        "counts": counts,
        "frameworks": all_frameworks,
        "references": all_references,
        "scale": scale,
        "summary": summary,
        "surfaces": surfaces,
    }


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", help="Project root to scan")
    parser.add_argument("--out", help="Workspace directory; writes inventory.json there")
    parser.add_argument("--inventory", help="Existing inventory.json to query")
    parser.add_argument("--query", help="Case-insensitive search in value/path")
    parser.add_argument("--kind", help="Filter by surface kind")
    parser.add_argument("--module", help="Filter by module")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--extra-pack", action="append", default=[], help="Extra pack file or directory")
    parser.add_argument("--list-packs", action="store_true", help="List available packs and exit")
    parser.add_argument("--full", action="store_true", help="Print full inventory")
    args = parser.parse_args(argv)

    if args.list_packs:
        root = Path(args.root).resolve() if args.root else None
        _print_json(
            [
                {
                    "id": p["id"],
                    "description": p.get("description", ""),
                    "source": p.get("_source", ""),
                    "surfaces": len(p.get("surfaces", [])),
                    "file_surfaces": len(p.get("file_surfaces", [])),
                }
                for p in load_packs(root, args.extra_pack)
            ]
        )
        return 0

    if args.inventory:
        try:
            data = json.loads(Path(args.inventory).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"ERROR: cannot read inventory: {exc}", file=sys.stderr)
            return 1
        items: Iterable[dict[str, Any]] = data.get("surfaces", [])
        if args.query:
            needle = args.query.lower()
            items = [
                i for i in items
                if needle in str(i.get("value", "")).lower()
                or needle in str(i.get("path", "")).lower()
            ]
        if args.kind:
            items = [i for i in items if i.get("kind") == args.kind]
        if args.module:
            items = [i for i in items if i.get("module") == args.module]
        selected = list(items)
        page = selected[args.offset : args.offset + args.limit]
        _print_json(
            {
                "total": len(selected),
                "offset": args.offset,
                "limit": args.limit,
                "surfaces": page,
            }
        )
        return 0

    if not args.root:
        parser.error("root is required unless --inventory is used")
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: root directory not found: {root}", file=sys.stderr)
        return 1
    try:
        inventory = build_inventory(root, args.extra_pack)
    except (ValueError, CodeGraphError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2 if isinstance(exc, CodeGraphError) else 1
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = root / out
        write_json(out / "inventory.json", inventory)
    if args.full:
        _print_json(inventory)
    else:
        _print_json(
            inventory["summary"]
            | {"inventory_file": str(Path(args.out) / "inventory.json") if args.out else None}
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
