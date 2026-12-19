#!/usr/bin/env python3
"""Run paired without-skill / with-skill evaluations through an external adapter.

The adapter is deliberately outside this repo's core: it receives a root, a prompt,
an output directory and the optional skill directory, runs the chosen agent, and
writes result.json. The harness pins commits, builds both prompts, aggregates the
paired metrics and writes results/latest.json plus a Markdown table.

See evals/README.md for the adapter protocol and adjudication rules.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent

RESULT_KEYS = {
    "capabilities_found": (int, float),
    "capabilities_expected": (int, float),
    "fabricated_evidence": (int, float),
    "seconds": (int, float),
    "tokens": (int, float),
}


def build_prompt(repo: dict[str, Any], mode: str) -> str:
    base = (
        f"Analyze the repository at the current working directory for the feature "
        f"'{repo['feature']}'. Produce a rebuild-ready functional analysis with capabilities, "
        "traceable code evidence, failure paths, requirements and acceptance criteria. "
        "Report how many real capabilities and fabricated evidence items you produced."
    )
    if mode == "with_skill":
        return (
            f"{base}\nUse the retrace skill at {SKILL}. Run the feature scope, complete the "
            "workspace, validate it, and leave the generated map.html in the workspace. "
            "Do not stop until the validator is green."
        )
    return (
        f"{base}\nDo not use the retrace skill or its scripts. Use your normal analysis "
        "method and write your findings as you see fit."
    )


def run_command(cmd: list[str], *args: str, cwd: Optional[Path] = None) -> int:
    proc = subprocess.run(cmd + list(args), cwd=str(cwd) if cwd else None, check=False)
    return proc.returncode


def load_result(out: Path) -> dict[str, Any]:
    path = out / "result.json"
    if not path.is_file():
        raise ValueError(f"adapter did not write {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, kinds in RESULT_KEYS.items():
        if key not in data or not isinstance(data[key], kinds) or isinstance(data[key], bool):
            raise ValueError(f"result.json missing numeric field {key}")
    return data


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(HERE / "repos.json"))
    parser.add_argument("--cache", default=str(HERE / ".cache"))
    parser.add_argument("--adapter", help="Override configured adapter command (space-separated)")
    parser.add_argument("--dry-run", action="store_true", help="Print prompts and exit")
    parser.add_argument("--only", help="Comma-separated repo names")
    args = parser.parse_args(argv)

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cache = Path(args.cache).resolve()
    only = {x.strip() for x in args.only.split(",")} if args.only else None
    adapter = args.adapter.split() if args.adapter else list(config.get("command") or [])
    rows: list[dict[str, Any]] = []

    for repo in config["repos"]:
        if only and repo["name"] not in only:
            continue
        for mode in config.get("runs", ["without_skill", "with_skill"]):
            prompt = build_prompt(repo, mode)
            prompt_path = HERE / "prompts" / f"{repo['name']}-{mode}.txt"
            prompt_path.parent.mkdir(parents=True, exist_ok=True)
            prompt_path.write_text(prompt + "\n", encoding="utf-8")
            if args.dry_run:
                print(f"--- {repo['name']} / {mode} ---")
                print(prompt)
                continue
            if not adapter:
                print("ERROR: no adapter command configured", file=sys.stderr)
                return 1
            repo_dir = cache / repo["name"]
            if not (repo_dir / ".git").exists():
                repo_dir.parent.mkdir(parents=True, exist_ok=True)
                code = run_command(["git", "clone", "--depth", "1", repo["url"], str(repo_dir)])
                if code != 0:
                    print(f"ERROR: clone failed for {repo['url']}", file=sys.stderr)
                    return 1
            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(repo_dir), capture_output=True, text=True, check=False
            ).stdout.strip()
            out = HERE / "results" / "runs" / f"{repo['name']}-{mode}"
            out.mkdir(parents=True, exist_ok=True)
            if (out / "result.json").exists():
                (out / "result.json").unlink()
            code = run_command(
                adapter,
                "--root", str(repo_dir),
                "--prompt", str(prompt_path),
                "--out", str(out),
                "--skill", str(SKILL) if mode == "with_skill" else "",
                "--mode", mode,
            )
            if code != 0:
                print(f"ERROR: adapter failed for {repo['name']}/{mode} (exit {code})", file=sys.stderr)
                return 1
            try:
                result = load_result(out)
            except ValueError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
            result.update(
                {
                    "repo": repo["name"],
                    "url": repo["url"],
                    "commit": commit,
                    "size_band": repo.get("size_band", ""),
                    "feature": repo["feature"],
                    "mode": mode,
                    "gold_capabilities": repo.get("gold_capabilities", []),
                }
            )
            rows.append(result)

    if args.dry_run:
        return 0
    results_dir = HERE / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    summary = {"runs": rows, "adapter": adapter}
    (results_dir / "latest.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Retrace evaluation results",
        "",
        "| Repo | Size | Feature | Run | Capabilities found/expected | Recall | Fabricated evidence | Seconds | Tokens | Commit |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        expected = r["capabilities_expected"] or 1
        recall = r["capabilities_found"] / expected
        lines.append(
            f"| {r['repo']} | {r['size_band']} | {r['feature']} | {r['mode']} "
            f"| {r['capabilities_found']}/{r['capabilities_expected']} | {recall:.0%} "
            f"| {r['fabricated_evidence']} | {r['seconds']:.1f} | {int(r['tokens'])} | {r['commit'][:12]} |"
        )
    (results_dir / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
