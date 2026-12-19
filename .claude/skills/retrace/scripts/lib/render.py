"""Generate shared workspace views and a self-contained HTML capability map."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Optional

from .core import load_json, today, write_text
from .markdown import strip_markdown_links
from .model import (
    BINDING_STATUSES,
    REQUIREMENT_STATUSES,
    capability_files,
    parse_capability,
    parse_id_list,
)
from .workspace import load_progress, load_state


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _manual_blocks(path: Path) -> str:
    if not path.is_file():
        return ""
    text = _read(path)
    blocks = re.findall(r"<!-- manual:start -->.*?<!-- manual:end -->", text, flags=re.S)
    return "\n\n".join(blocks)


def _append_manual(path: Path, content: str) -> str:
    preserved = _manual_blocks(path)
    if preserved:
        content = content.rstrip() + "\n\n## Manual notes\n\n" + preserved + "\n"
    return content


def _collect(workspace: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    pages = []
    for path in capability_files(workspace):
        page = parse_capability(path)
        pages.append(page)
    progress = load_progress(workspace) or {}
    state = load_state(workspace)
    return pages, {"progress": progress, "state": state}


def _status_counts(pages: list[dict[str, Any]]) -> dict[str, int]:
    counts = {s: 0 for s in REQUIREMENT_STATUSES}
    for page in pages:
        for row in page["requirements"]:
            status = row.get("status", "")
            if status in counts:
                counts[status] += 1
    return counts


def _req_rows(pages: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for page in pages:
        for row in page["requirements"]:
            item = dict(row)
            item["capability"] = page["slug"]
            rows.append(item)
    return rows


def _write_generated(path: Path, content: str) -> None:
    write_text(path, _append_manual(path, content))


def render_workspace(workspace: Path, root: Path) -> dict[str, Any]:
    pages, loaded = _collect(workspace)
    progress = loaded["progress"]
    state = loaded["state"]
    counts = _status_counts(pages)
    reqs = _req_rows(pages)
    mode = progress.get("mode") or (state.get("workspace") or {}).get("mode") or "feature"
    coverage = (
        "complete"
        if progress.get("mode") == "full" and not progress.get("queue") and not progress.get("blocked")
        else "partial"
    )
    scope = progress.get("scope") or ""

    # findings and glossary are authored sources; create once, never overwrite.
    if not (workspace / "findings.md").is_file():
        write_text(workspace / "findings.md", "# Findings\n\nNo open findings.\n")
    if not (workspace / "glossary.md").is_file():
        write_text(workspace / "glossary.md", "# Glossary\n\nNo defined terms yet.\n")

    readme = [
        "# Retrace workspace",
        "",
        f"- Mode: `{mode}`",
        f"- Scope: {scope or '—'}",
        f"- Coverage: `{coverage}`",
        f"- Generated: {today()}",
        f"- Shareable map: [map.html](map.html)",
        "",
        "## Capabilities",
        "",
        "| Capability | Actor | Modules | Requirements | Freshness |",
        "|---|---|---|---|---|",
    ]
    state_caps = state.get("capabilities") or {}
    for page in pages:
        meta = page["meta"]
        fresh = (state_caps.get(page["slug"]) or {}).get("freshness", "unknown")
        readme.append(
            f"| [{meta.get('title', page['slug'])}](capabilities/{page['slug']}.md) "
            f"| {meta.get('actor', '')} | {', '.join(meta.get('modules', []))} "
            f"| {len(page['requirements'])} | {fresh} |"
        )
    if not pages:
        readme.append("| — | — | — | — | — |")
    readme += [
        "",
        "## Requirement status counts",
        "",
    ]
    for status in REQUIREMENT_STATUSES:
        label = "binding" if status in BINDING_STATUSES else "non-binding"
        readme.append(f"- `{status}` ({label}): {counts[status]}")
    readme += [
        "",
        "Only `build` and `no-build` are binding. `observed` is reference, "
        "`proposed` is non-binding and `open` requires its linked finding.",
        "",
        "## Freshness",
        "",
    ]
    stale = [s for s, r in state_caps.items() if r.get("freshness") == "needs-review"]
    readme.append("Needs review: " + (", ".join(sorted(stale)) if stale else "none"))
    readme += ["", "## Limits", "", "- Feature and quick workspaces stay `partial`; unexamined areas are unknown, not absent."]
    _write_generated(workspace / "README.md", "\n".join(readme) + "\n")

    overview = [
        "# Overview",
        "",
        "Generated from capability metadata. See `map.html` for the visual map.",
        "",
        "## Actors and capabilities",
        "",
    ]
    for page in pages:
        meta = page["meta"]
        overview += [
            f"### {meta.get('title', page['slug'])}",
            "",
            f"- Actor: {meta.get('actor', '')}",
            f"- Modules: {', '.join(meta.get('modules', []))}",
            f"- Surfaces: {', '.join(meta.get('surfaces', [])) or '—'}",
            f"- Page: [capabilities/{page['slug']}.md](capabilities/{page['slug']}.md)",
            "",
        ]
    _write_generated(workspace / "overview.md", "\n".join(overview) + "\n")

    coverage_lines = [
        "# Coverage",
        "",
        f"Coverage is `{coverage}` for scope: {scope or '—'}.",
        "",
        "| Surface | Capability | State |",
        "|---|---|---|",
    ]
    for page in pages:
        surfaces = page["meta"].get("surfaces", []) or ["—"]
        for surface in surfaces:
            coverage_lines.append(f"| {surface} | {page['slug']} | Analyzed |")
    for item in progress.get("blocked", []):
        coverage_lines.append(
            f"| blocked batch | {item.get('slug', '')} | {item.get('reason', '')} |"
        )
    coverage_lines += ["", "## Gaps", "", "- Unlisted surfaces are outside the current scope and remain unknown."]
    _write_generated(workspace / "coverage.md", "\n".join(coverage_lines) + "\n")

    functional = [
        "# Functional document",
        "",
        "Technology-neutral rebuild baseline derived from capability pages.",
        "",
        "## Status legend",
        "",
        "Only `build` and `no-build` are binding. `observed` is reference, "
        "`proposed` is non-binding and `open` requires its linked finding.",
        "",
        f"Visible warning: {counts['proposed']} proposed row(s) and {counts['open']} open row(s) "
        "are not binding build scope.",
        "",
        "## Capability narratives",
        "",
    ]
    for page in pages:
        meta = page["meta"]
        functional += [
            f"### {meta.get('title', page['slug'])}",
            "",
            page.get("rebuild_brief", "").strip(),
            "",
        ]
    functional += [
        "## Requirement catalog",
        "",
        "| ID | Type | Status | Capability | Rules | Requirement | Acceptance criteria | Basis |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in reqs:
        functional.append(
            f"| {row.get('id', '')} | {row.get('type', '')} | {row.get('status', '')} "
            f"| {row.get('capability', '')} | {row.get('rules', '')} "
            f"| {row.get('requirement', '')} | {row.get('criteria', '')} | {row.get('basis', '')} |"
        )
    functional += [
        "",
        "## Acceptance criteria",
        "",
        "| ID | Requirement | Criterion |",
        "|---|---|---|",
    ]
    for page in pages:
        for row in page["criteria"]:
            functional.append(
                f"| {row.get('id', '')} | {row.get('requirement', '')} | {row.get('criterion', '')} |"
            )
    _write_generated(workspace / "functional-document.md", "\n".join(functional) + "\n")

    write_text(workspace / "map.html", _render_html(pages, progress, counts))

    return {
        "capabilities": len(pages),
        "requirement_counts": counts,
        "mode": mode,
        "coverage": coverage,
        "files": [
            "README.md",
            "overview.md",
            "coverage.md",
            "functional-document.md",
            "map.html",
        ],
    }


def _render_flow_svg(flow: dict[str, Any]) -> str:
    nodes = [n for n in flow.get("nodes", []) if isinstance(n, dict) and n.get("id")]
    edges = [e for e in flow.get("edges", []) if isinstance(e, dict) and e.get("from") and e.get("to")]
    if not nodes:
        return ""
    ids = [str(n["id"]) for n in nodes]
    idset = set(ids)
    adjacency: dict[str, list[str]] = {i: [] for i in ids}
    indeg = {i: 0 for i in ids}
    for edge in edges:
        a, b = str(edge["from"]), str(edge["to"])
        if a in idset and b in idset and b not in adjacency[a]:
            adjacency[a].append(b)
            indeg[b] += 1
    queue = [i for i in ids if indeg[i] == 0]
    layer = {i: 0 for i in ids}
    order = []
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        for nxt in adjacency[cur]:
            layer[nxt] = max(layer[nxt], layer[cur] + 1)
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    for i in ids:
        if i not in order:
            layer[i] = 1 + (layer.get(i, 0))
    layers: dict[int, list[str]] = {}
    for i in ids:
        layers.setdefault(layer[i], []).append(i)
    col_width, row_height, box_w, box_h = 220, 78, 170, 44
    width = max(360, (max(layers) + 1) * col_width + 20)
    height = max(120, max(len(v) for v in layers.values()) * row_height + 20)
    pos: dict[str, tuple[int, int]] = {}
    for l, members in layers.items():
        for r, node_id in enumerate(members):
            pos[node_id] = (20 + l * col_width, 20 + r * row_height)
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        'aria-label="Capability flow diagram" xmlns="http://www.w3.org/2000/svg">',
        '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" '
        'orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#64748b"/></marker></defs>',
    ]
    for edge in edges:
        a, b = str(edge["from"]), str(edge["to"])
        if a not in pos or b not in pos:
            continue
        x1, y1 = pos[a]
        x2, y2 = pos[b]
        parts.append(
            f'<line x1="{x1 + box_w}" y1="{y1 + box_h // 2}" x2="{x2}" y2="{y2 + box_h // 2}" '
            'stroke="#64748b" stroke-width="1.5" marker-end="url(#arrow)"/>'
        )
    labels = {str(n["id"]): str(n.get("label", n["id"])) for n in nodes}
    for node_id in ids:
        x, y = pos[node_id]
        label = html.escape(labels[node_id][:28])
        parts.append(
            f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="8" '
            'fill="#ffffff" stroke="#334155"/>'
            f'<text x="{x + box_w // 2}" y="{y + box_h // 2 + 4}" text-anchor="middle" '
            f'font-family="system-ui,sans-serif" font-size="12" fill="#0f172a">{label}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def _render_html(
    pages: list[dict[str, Any]], progress: dict[str, Any], counts: dict[str, int]
) -> str:
    cards = []
    for page in pages:
        meta = page["meta"]
        flow = page.get("flow")
        diagram = f'<div class="diagram">{_render_flow_svg(flow)}</div>' if flow else ""
        surfaces = "".join(
            f"<li>{html.escape(str(s))}</li>" for s in (meta.get("surfaces") or [])
        )
        cards.append(
            "<article class=\"card\">"
            f"<h2>{html.escape(str(meta.get('title', page['slug'])))}</h2>"
            f"<p class=\"actor\">{html.escape(str(meta.get('actor', '')))}</p>"
            f"<p class=\"modules\">{html.escape(', '.join(meta.get('modules', [])))}</p>"
            f"<ul>{surfaces}</ul>{diagram}"
            f"<p><a href=\"capabilities/{html.escape(page['slug'])}.md\">Open capability page</a></p>"
            "</article>"
        )
    if not cards:
        cards.append("<article class=\"card\"><p>No capability pages yet.</p></article>")
    status_badges = " ".join(
        f'<span class="badge">{html.escape(s)}: {counts[s]}</span>'
        for s in REQUIREMENT_STATUSES
    )
    mode = html.escape(str(progress.get("mode", "feature")))
    scope = html.escape(str(progress.get("scope", "") or "—"))
    queue = progress.get("queue", [])
    done = progress.get("done", [])
    body = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Retrace capability map</title>
<style>
:root {{ --bg:#f8fafc; --card:#ffffff; --ink:#0f172a; --muted:#475569; --line:#cbd5e1; --accent:#2563eb; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:32px; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif; }}
header {{ max-width:1100px; margin:0 auto 24px; }}
h1 {{ margin:0 0 8px; font-size:28px; }}
h2 {{ margin:0 0 6px; font-size:19px; }}
.meta {{ color:var(--muted); margin:0; }}
.badges {{ margin:16px 0 0; }}
.badge {{ display:inline-block; margin:0 6px 6px 0; padding:3px 9px; border:1px solid var(--line); border-radius:999px; background:#fff; font-size:12px; }}
main {{ max-width:1100px; margin:0 auto; display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:18px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px; }}
.actor {{ margin:0; color:var(--muted); }}
.modules {{ margin:4px 0 8px; font-family:ui-monospace,SFMono-Regular,Consolas,monospace; font-size:12px; color:var(--accent); }}
ul {{ margin:8px 0; padding-left:20px; color:var(--muted); }}
.diagram {{ margin:12px 0; padding:8px; border:1px solid var(--line); border-radius:8px; background:#f8fafc; overflow-x:auto; }}
a {{ color:var(--accent); }}
footer {{ max-width:1100px; margin:24px auto 0; color:var(--muted); font-size:12px; }}
</style>
</head>
<body>
<header>
<h1>Retrace capability map</h1>
<p class="meta">Mode: {mode} · Scope: {scope} · Queue: {len(queue)} · Done: {len(done)}</p>
<div class="badges">{status_badges}</div>
</header>
<main>
{''.join(cards)}
</main>
<footer>Only build and no-build are binding. Generated offline by retrace; no external assets.</footer>
</body>
</html>
"""
    return body
