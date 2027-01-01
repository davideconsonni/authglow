"""GitHub CLI wrappers, issue graph discovery and trusted issue context."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Set

from scripts.factory.batch_plan import Graph, IssueNode
from scripts.factory.errors import BatchError

TRUSTED_COMMENT_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def _run(
    cmd: Sequence[str],
    cwd: Optional[Path] = None,
    *,
    timeout: Optional[int] = None,
    input_text: Optional[str] = None,
    env: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(part) for part in cmd],
        cwd=cwd,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


class GitHub:
    """Thin gh-CLI wrapper used by batch planning and issue context."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self.repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""

    def _gh(
        self, *args: str, input_text: Optional[str] = None
    ) -> subprocess.CompletedProcess[str]:
        return _run(["gh", *args], self.repo_root, input_text=input_text, timeout=120)

    def api(self, path: str, *, paginate: bool = False) -> object:
        args = ["api"]
        if paginate:
            args += ["--paginate", "--slurp"]
        args.append(path)
        result = self._gh(*args)
        if result.returncode != 0:
            raise BatchError(f"gh api {path} failed:\n{result.stderr}")
        try:
            data = json.loads(result.stdout or "null")
        except json.JSONDecodeError as exc:
            raise BatchError(f"Invalid JSON from gh api {path}: {exc}") from exc
        if paginate and isinstance(data, list):
            flat: List[object] = []
            for page in data:
                if isinstance(page, list):
                    flat.extend(page)
                else:
                    flat.append(page)
            return flat
        return data

    def issue(self, number: int) -> dict[str, object]:
        data = self.api(f"repos/{self.repo}/issues/{number}")
        if not isinstance(data, dict):
            raise BatchError(f"Issue #{number} payload is not an object")
        return data

    def comment(self, number: int, body: str) -> None:
        result = self._gh("issue", "comment", str(number), "--body-file", "-", input_text=body)
        if result.returncode != 0:
            print(f"warning: could not comment on #{number}: {result.stderr}", file=sys.stderr)

    def edit_labels(
        self,
        number: int,
        *,
        add: Sequence[str] = (),
        remove: Sequence[str] = (),
    ) -> None:
        args = ["issue", "edit", str(number)]
        for label in add:
            args += ["--add-label", label]
        for label in remove:
            args += ["--remove-label", label]
        if len(args) == 3:
            return
        result = self._gh(*args)
        if result.returncode != 0:
            print(f"warning: label edit failed on #{number}: {result.stderr}", file=sys.stderr)

    def issue_view_json(self, number: int) -> dict[str, object]:
        result = self._gh(
            "issue",
            "view",
            str(number),
            "--json",
            "number,title,body,labels,comments",
        )
        if result.returncode != 0:
            raise BatchError(f"gh issue view #{number} failed:\n{result.stderr}")
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise BatchError(f"Invalid JSON from gh issue view #{number}: {exc}") from exc
        if not isinstance(data, dict):
            raise BatchError(f"Issue #{number} view is not an object")
        return data


def _labels_from_payload(payload: dict[str, object]) -> frozenset[str]:
    raw = payload.get("labels") or []
    labels: Set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                labels.add(item["name"])
            elif isinstance(item, str):
                labels.add(item)
    return frozenset(labels)


def fetch_graph(root: int, gh: GitHub) -> Graph:
    """Discover descendants recursively and their GitHub blocked_by edges."""
    nodes: dict[int, IssueNode] = {}
    order: List[int] = []
    external_states: dict[int, str] = {}

    def visit(parent: int) -> None:
        subs = gh.api(f"repos/{gh.repo}/issues/{parent}/sub_issues", paginate=True)
        if not isinstance(subs, list):
            return
        for sub in subs:
            if not isinstance(sub, dict):
                continue
            number = int(sub["number"])
            if number == root or number in nodes:
                continue
            detail = gh.issue(number)
            blockers_payload = gh.api(
                f"repos/{gh.repo}/issues/{number}/dependencies/blocked_by",
                paginate=True,
            )
            blockers: List[int] = []
            if isinstance(blockers_payload, list):
                for blocker in blockers_payload:
                    if not isinstance(blocker, dict):
                        continue
                    blocker_number = int(blocker["number"])
                    blockers.append(blocker_number)
                    if isinstance(blocker.get("state"), str):
                        external_states[blocker_number] = blocker["state"]
            nodes[number] = IssueNode(
                number=number,
                title=str(detail.get("title") or sub.get("title") or ""),
                state=str(detail.get("state") or sub.get("state") or "open"),
                labels=_labels_from_payload(detail),
                blockers=tuple(blockers),
            )
            order.append(number)
            visit(number)

    visit(root)
    return Graph(
        root=root,
        nodes=nodes,
        order=tuple(order),
        external_states=external_states,
    )


def comment_allowed(comment: dict[str, object]) -> bool:
    """Only trusted issue participants and the workflow bot may feed the prompt."""
    association = str(comment.get("authorAssociation") or "").upper()
    if association in TRUSTED_COMMENT_ASSOCIATIONS:
        return True
    author = comment.get("author") or {}
    login = author.get("login") if isinstance(author, dict) else None
    return login == "github-actions"


def prepare_issue_context(number: int, target_dir: Path, gh: GitHub) -> None:
    """Write issue.md, issue-body.md and issue-spec.md with filtered comments."""
    """Write the same issue files the single-issue factory workflow prepares."""
    data = gh.issue_view_json(number)
    title = str(data.get("title") or "")
    body = str(data.get("body") or "")
    labels = data.get("labels") or []
    label_names = (
        [str(item.get("name") if isinstance(item, dict) else item) for item in labels]
        if isinstance(labels, list)
        else []
    )
    comments = data.get("comments") or []
    comment_lines: List[str] = []
    spec_comments: List[str] = []
    if isinstance(comments, list):
        for comment in comments:
            if not isinstance(comment, dict):
                continue
            if not comment_allowed(comment):
                continue
            comment_body = str(comment.get("body") or "")
            author = comment.get("author") or {}
            login = author.get("login") if isinstance(author, dict) else None
            comment_lines.append(f"- {comment_body}")
            if login != "github-actions":
                spec_comments.append(f"- {comment_body}")

    target_dir.mkdir(parents=True, exist_ok=True)
    issue_md = (
        f"# Issue #{data.get('number', number)}: {title}\n\n"
        f"{body}\n\n## Labels\n{', '.join(label_names)}\n\n## Comments\n"
        + "\n".join(comment_lines)
    )
    (target_dir / "issue.md").write_text(issue_md, encoding="utf-8")
    (target_dir / "issue-body.md").write_text(body, encoding="utf-8")
    spec = f"## Issue\n**#{number} — {title}**\n\n{body}"
    if spec_comments:
        spec += "\n\n### Issue comments\n\n" + "\n".join(spec_comments)
    (target_dir / "issue-spec.md").write_text(spec + "\n", encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Prepare factory issue context files")
    parser.add_argument("--issue-number", type=int, required=True)
    parser.add_argument("--target-dir", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    prepare_issue_context(
        args.issue_number,
        args.target_dir,
        GitHub(args.repo_root.resolve()),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
