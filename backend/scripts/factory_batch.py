#!/usr/bin/env python3
"""Epic/batch mode for the factory: process sub-issues into one epic branch.

Triggered when the ``factory`` label is applied to an issue that has GitHub
sub-issues. The issue is treated as a container/spec: descendants are
processed one at a time in blocker-respecting order on ``factory/epic-<N>``,
each child reusing the normal ``FactoryLoop`` (agent + delta/full gate +
repair loop) against the epic branch as base. A green child is integrated into
the epic branch automatically; no PR is opened per child. When every
descendant is closed or integrated, the final full gate runs once and the
workflow opens a single PR closing the spec and all descendants.

Durable state lives on the epic branch: integration commits carry a
``Factory-Issue: #<n>`` trailer. A paused run resumes by re-applying the
``factory`` label to the spec (or via workflow_dispatch).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Set

try:  # imported as a package by tests
    from scripts import factory_loop
except ImportError:  # executed directly
    import factory_loop  # type: ignore[no-redef]

INTEGRATED_RE = re.compile(r"(?im)^Factory-Issue:\s*#(\d+)\s*$")
PAUSE_LABELS = ("needs-info", "factory-failed")


class BatchError(RuntimeError):
    """Fatal batch error; branch state is preserved for the next resume."""


@dataclass(frozen=True)
class IssueNode:
    number: int
    title: str
    state: str
    labels: frozenset[str]
    blockers: tuple[int, ...] = ()


@dataclass(frozen=True)
class Graph:
    root: int
    nodes: dict[int, IssueNode]
    order: tuple[int, ...]
    external_states: dict[int, str]


@dataclass(frozen=True)
class Action:
    kind: str  # "done" | "cycle" | "wait" | "start" | "resume"
    issue: Optional[int] = None
    resume_needs_info: bool = False
    waiting_blockers: tuple[int, ...] = ()
    cycle_nodes: tuple[int, ...] = ()


def parse_integrated(text: str) -> Set[int]:
    """Extract child numbers from ``Factory-Issue: #N`` commit trailers."""
    return {int(match.group(1)) for match in INTEGRATED_RE.finditer(text)}


def is_done(node: IssueNode, integrated: Iterable[int]) -> bool:
    return node.state.lower() == "closed" or node.number in set(integrated)


def blockers_satisfied(graph: Graph, node: IssueNode, integrated: Iterable[int]) -> bool:
    integrated_set = set(integrated)
    for blocker in node.blockers:
        blocker_node = graph.nodes.get(blocker)
        if blocker_node is not None:
            if not is_done(blocker_node, integrated_set):
                return False
        elif graph.external_states.get(blocker, "open").lower() != "closed":
            return False
    return True


def find_cycle(graph: Graph, integrated: Iterable[int]) -> tuple[int, ...]:
    """Return remaining nodes in/after a blocker cycle (empty when acyclic)."""
    integrated_set = set(integrated)
    remaining = {
        number for number in graph.order if not is_done(graph.nodes[number], integrated_set)
    }
    indegree: dict[int, int] = dict.fromkeys(remaining, 0)
    dependents: dict[int, List[int]] = {number: [] for number in remaining}
    for number in remaining:
        node = graph.nodes[number]
        for blocker in node.blockers:
            if blocker in remaining:
                indegree[number] += 1
                dependents[blocker].append(number)
    queue = [number for number in graph.order if number in remaining and indegree[number] == 0]
    processed: Set[int] = set()
    while queue:
        current = queue.pop(0)
        processed.add(current)
        for dependent in dependents[current]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                queue.append(dependent)
    leftover = [number for number in graph.order if number in remaining and number not in processed]
    return tuple(leftover)


def plan_next(
    graph: Graph,
    integrated: Iterable[int],
    resumable: Iterable[int] = (),
    resume_needs_info: Iterable[int] = (),
) -> Action:
    """Decide the single next batch action without executing anything."""
    integrated_set = set(integrated)
    resumable_set = set(resumable) & set(graph.order)
    needs_info_set = set(resume_needs_info) & set(graph.order)

    cycle = find_cycle(graph, integrated_set)
    if cycle:
        return Action("cycle", cycle_nodes=cycle)

    remaining = [
        number for number in graph.order if not is_done(graph.nodes[number], integrated_set)
    ]
    if not remaining:
        return Action("done")

    for number in graph.order:
        if number not in remaining or number not in resumable_set:
            continue
        if blockers_satisfied(graph, graph.nodes[number], integrated_set):
            return Action(
                "resume",
                issue=number,
                resume_needs_info=number in needs_info_set,
            )

    ready = [
        number
        for number in remaining
        if blockers_satisfied(graph, graph.nodes[number], integrated_set)
    ]
    if ready:
        return Action("start", issue=ready[0])

    waiting: Set[int] = set()
    for number in remaining:
        for blocker in graph.nodes[number].blockers:
            if (
                blocker not in graph.nodes
                and graph.external_states.get(blocker, "open").lower() != "closed"
            ):
                waiting.add(blocker)
    return Action("wait", waiting_blockers=tuple(sorted(waiting)))


def _blocker_label(blocker: int, graph: Graph, integrated_set: Set[int]) -> str:
    blocker_node = graph.nodes.get(blocker)
    if blocker_node is None:
        state = graph.external_states.get(blocker, "open").lower()
        return f"#{blocker} (external, {state})"
    if blocker_node.state.lower() == "closed":
        return f"#{blocker} (closed)"
    if blocker in integrated_set:
        return f"#{blocker} (integrated)"
    return f"#{blocker} (open)"


def _child_state(
    node: IssueNode, graph: Graph, integrated_set: Set[int], resumable_set: Set[int]
) -> str:
    if node.state.lower() == "closed":
        return "closed"
    if node.number in integrated_set:
        return "integrated"
    if not blockers_satisfied(graph, node, integrated_set):
        return "waiting"
    if node.number in resumable_set:
        return "resume"
    return "ready"


def projected_order(
    graph: Graph,
    integrated: Iterable[int],
    *,
    resumable: Iterable[int] = (),
    resume_needs_info: Iterable[int] = (),
) -> tuple[List[int], Action]:
    """Simulate the greedy ``plan_next`` loop without executing any child."""
    resumable_set = set(resumable)
    predicted: List[int] = []
    simulated: Set[int] = set(integrated)
    action = Action("done")
    for _ in range(len(graph.order) + 1):
        action = plan_next(
            graph,
            simulated,
            resumable=resumable_set,
            resume_needs_info=resume_needs_info,
        )
        if action.kind in ("start", "resume") and action.issue is not None:
            predicted.append(action.issue)
            simulated.add(action.issue)
            continue
        break
    return predicted, action


def build_batch_plan(
    graph: Graph,
    integrated: Iterable[int],
    *,
    resumable: Iterable[int] = (),
    resume_needs_info: Iterable[int] = (),
) -> str:
    """Render the batch map (child states, blockers, projected order) as Markdown."""
    integrated_set = set(integrated)
    resumable_set = set(resumable)
    predicted, terminal = projected_order(
        graph,
        integrated_set,
        resumable=resumable_set,
        resume_needs_info=resume_needs_info,
    )
    position = {number: index for index, number in enumerate(predicted, start=1)}

    lines = [
        f"### Factory batch plan — epic #{graph.root}",
        "",
        "| Issue | Title | State | Blockers | Planned |",
        "|---|---|---|---|---|",
    ]
    for number in graph.order:
        node = graph.nodes[number]
        state = _child_state(node, graph, integrated_set, resumable_set)
        blockers = ", ".join(
            _blocker_label(blocker, graph, integrated_set) for blocker in node.blockers
        )
        title = node.title.replace("|", "\\|")
        planned = str(position[number]) if number in position else "—"
        lines.append(f"| #{number} | {title} | {state} | {blockers or '—'} | {planned} |")
    lines.append("")
    if predicted:
        lines.append("Planned order: " + " → ".join(f"#{number}" for number in predicted))
    else:
        lines.append("Planned order: — (nothing runnable)")
    if terminal.kind == "wait" and terminal.waiting_blockers:
        lines.append(
            "Waiting on external open blockers: "
            + ", ".join(f"#{number}" for number in terminal.waiting_blockers)
        )
    elif terminal.kind == "cycle" and terminal.cycle_nodes:
        lines.append(
            "Dependency cycle: " + ", ".join(f"#{number}" for number in terminal.cycle_nodes)
        )
    return "\n".join(lines)


# --------------------------------------------------------------------- gh/git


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
    """Thin gh-CLI wrapper for the batch orchestration."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self.repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""

    def _gh(self, *args: str, input_text: Optional[str] = None) -> subprocess.CompletedProcess[str]:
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


TRUSTED_COMMENT_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def _comment_allowed(comment: dict[str, object]) -> bool:
    """Only trusted issue participants and the workflow bot may feed the prompt."""
    association = str(comment.get("authorAssociation") or "").upper()
    if association in TRUSTED_COMMENT_ASSOCIATIONS:
        return True
    author = comment.get("author") or {}
    login = author.get("login") if isinstance(author, dict) else None
    return login == "github-actions"


def prepare_issue_context(number: int, target_dir: Path, gh: GitHub) -> None:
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
            if not _comment_allowed(comment):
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
        f"{body}\n\n## Labels\n{', '.join(label_names)}\n\n## Comments\n" + "\n".join(comment_lines)
    )
    (target_dir / "issue.md").write_text(issue_md, encoding="utf-8")
    (target_dir / "issue-body.md").write_text(body, encoding="utf-8")
    spec = f"## Issue\n**#{number} — {title}**\n\n{body}"
    if spec_comments:
        spec += "\n\n### Issue comments\n\n" + "\n".join(spec_comments)
    (target_dir / "issue-spec.md").write_text(spec + "\n", encoding="utf-8")


class BatchRunner:
    """Run batch children sequentially on the epic branch."""

    def __init__(
        self,
        repo_root: Path,
        factory_dir: Path,
        spec_issue: int,
        base_ref: str = "main",
        epic_branch: str = "",
        max_repairs: int = 2,
        max_minutes: int = 300,
        initial_timeout: int = 1500,
        repair_timeout: int = 900,
        push_enabled: bool = True,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.factory_dir = factory_dir
        self.push_enabled = push_enabled
        self.result_file = self.factory_dir / "result.json"
        self.root = spec_issue
        self.base_ref = base_ref
        self.epic_branch = epic_branch or f"factory/epic-{spec_issue}"
        self.max_repairs = max_repairs
        self.max_minutes = max_minutes
        self.initial_timeout = initial_timeout
        self.repair_timeout = repair_timeout
        self._batch_warmup_done = False
        self.start_time = time.monotonic()
        self.gh = GitHub(self.repo_root)
        self.integrated: Set[int] = set()
        self.child_summaries: List[str] = []
        self.graph: Graph = Graph(
            root=spec_issue,
            nodes={},
            order=(),
            external_states={},
        )

    # ------------------------------------------------------------------ helpers

    def _set_output(self, key: str, value: str) -> None:
        path = os.environ.get("GITHUB_OUTPUT")
        if not path:
            return
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{key}={value}\n")

    def _finish(self, blocked: bool, code: int = 0) -> int:
        self._set_output("blocked", "true" if blocked else "false")
        return code

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return _run(["git", *args], self.repo_root, env=factory_loop.git_auth_env())

    def _git_ok(self, *args: str) -> str:
        result = self._git(*args)
        if result.returncode != 0:
            raise BatchError(f"git {' '.join(args)} failed:\n{result.stdout}{result.stderr}")
        return result.stdout

    def _current_branch(self) -> str:
        return self._git_ok("rev-parse", "--abbrev-ref", "HEAD").strip()

    def _write_result(self, status: str, message: str = "") -> None:
        self.factory_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "status": status,
            "issue": str(self.root),
            "branch": self.epic_branch,
            "message": message[:2000],
        }
        self.result_file.write_text(
            json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def _push_epic(self) -> None:
        if not self.push_enabled:
            print("Epic push disabled in agent/gate job.", flush=True)
            return
        result = self._git("push", "origin", f"HEAD:refs/heads/{self.epic_branch}")
        if result.returncode != 0:
            raise BatchError(
                f"Could not push epic branch {self.epic_branch}:\n{result.stdout}{result.stderr}"
            )
        self._git(
            "fetch",
            "origin",
            f"{self.epic_branch}:refs/remotes/origin/{self.epic_branch}",
        )

    def _merge_origin_main(self) -> None:
        ancestor = self._git("merge-base", "--is-ancestor", f"origin/{self.base_ref}", "HEAD")
        if ancestor.returncode == 0:
            return
        merge = self._git("merge", "--no-edit", f"origin/{self.base_ref}")
        if merge.returncode != 0:
            if self._git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode != 0:
                raise BatchError(
                    f"Could not merge origin/{self.base_ref} into {self.epic_branch}:\n"
                    f"{merge.stdout}{merge.stderr}"
                )
            print(
                f"Merging origin/{self.base_ref} into {self.epic_branch} conflicts; "
                "invoking the agent to resolve it.",
                flush=True,
            )
            self._resolve_origin_main_conflict()
        self._push_epic()

    def _resolve_origin_main_conflict(self) -> None:
        """Resolve a conflicted origin/<base> merge on the epic branch with the agent."""
        conflict_dir = self.factory_dir / "batch-conflict"
        prepare_issue_context(self.root, conflict_dir, self.gh)
        loop = factory_loop.FactoryLoop(
            repo_root=self.repo_root,
            factory_dir=conflict_dir,
            issue_number=str(self.root),
            base_ref=self.base_ref,
            branch=self.epic_branch,
            max_repairs=0,
            initial_timeout=self.initial_timeout,
            repair_timeout=self.repair_timeout,
            codegraph_warmup=not self._batch_warmup_done,
        )
        self._batch_warmup_done = True
        try:
            loop.resolve_in_progress_conflict()
        except factory_loop.LoopError as exc:
            self._git("merge", "--abort")
            raise BatchError(
                f"Merging origin/{self.base_ref} into {self.epic_branch} conflicts and "
                f"automatic resolution failed: {exc}\n"
                "Resolve it manually or restart the batch after updating main."
            ) from exc

    def _ensure_epic_published(self) -> None:
        """Publish the epic branch so origin/<epic> exists for child gates."""
        self._push_epic()

    def _integrated_from_epic(self, ref: str = "HEAD") -> Set[int]:
        log = self._git_ok("log", "--format=%B", ref)
        return parse_integrated(log)

    def _epic_ref(self) -> Optional[str]:
        for candidate in (f"origin/{self.epic_branch}", self.epic_branch):
            probe = self._git("rev-parse", "--verify", "--quiet", candidate)
            if probe.returncode == 0:
                return candidate
        return None

    def _child_branch(self, child: int) -> str:
        # Sibling of the epic branch: git cannot store both
        # refs/heads/<epic> and refs/heads/<epic>/issue-<child>.
        return f"{self.epic_branch}-issue-{child}"

    def _child_is_wip(self, branch: str) -> bool:
        result = self._git(
            "log", "--no-merges", "-1", "--format=%B", f"{self.epic_branch}..{branch}"
        )
        return result.returncode == 0 and factory_loop.has_wip_trailer(result.stdout)

    def _remote_child_branches(self) -> Set[int]:
        result = self._git("ls-remote", "--heads", "origin")
        numbers: Set[int] = set()
        prefix = f"refs/heads/{self.epic_branch}-issue-"
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) != 2:
                continue
            ref = parts[1]
            if ref.startswith(prefix):
                suffix = ref[len(prefix) :]
                if suffix.isdigit():
                    numbers.add(int(suffix))
        return numbers

    def _resume_sets(self) -> tuple[Set[int], Set[int]]:
        resumable: Set[int] = set(self._remote_child_branches())
        needs_info_resume: Set[int] = set()
        for number, node in self.graph.nodes.items():
            if node.labels & set(PAUSE_LABELS):
                resumable.add(number)
                if "needs-info" in node.labels:
                    needs_info_resume.add(number)
        return resumable, needs_info_resume

    def _publish_plan(self, markdown: str) -> None:
        print("\n=== Batch plan ===", flush=True)
        print(markdown, flush=True)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            try:
                with open(summary_path, "a", encoding="utf-8") as handle:
                    handle.write(markdown + "\n")
            except OSError as exc:
                print(f"warning: could not write step summary: {exc}", file=sys.stderr)
        self.gh.comment(self.root, markdown[:3500])

    def _failure_summary(self, text: str) -> None:
        self.factory_dir.mkdir(parents=True, exist_ok=True)
        (self.factory_dir / "failure-summary.md").write_text(text, encoding="utf-8")

    def _pause_parent(self, message: str, *, label: Optional[str] = None) -> int:
        end = "Riapplica la label `factory` su questa spec per riprendere."
        self.gh.comment(self.root, f"{message}\n\n{end}")
        self.gh.edit_labels(
            self.root,
            remove=["factory"],
            add=[label] if label else [],
        )
        return self._finish(True, 0)

    def _fail(self, message: str) -> int:
        self._failure_summary(message)
        print(f"::error::{message}", file=sys.stderr)
        self.gh.comment(self.root, message[:3500])
        self.gh.edit_labels(self.root, remove=["factory"])
        return self._finish(True, 1)

    # ------------------------------------------------------------------ children

    def _run_child(self, child: int, *, resume_needs_info: bool) -> str:
        """Run the normal factory loop for one child; returns 'ok'|'needs-info'|'failed'."""
        child_dir = self.factory_dir / "children" / str(child)
        child_dir.mkdir(parents=True, exist_ok=True)
        prepare_issue_context(child, child_dir, self.gh)

        node = self.graph.nodes[child]
        if "factory-failed" in node.labels or "needs-info" in node.labels:
            self.gh.edit_labels(child, remove=["factory-failed", "needs-info"])

        child_branch = self._child_branch(child)
        remote_children = self._remote_child_branches()
        if child in remote_children:
            fetch = self._git(
                "fetch", "origin", f"{child_branch}:refs/remotes/origin/{child_branch}"
            )
            if fetch.returncode != 0:
                raise BatchError(f"Could not fetch {child_branch}:\n{fetch.stderr}")
            checkout = self._git("checkout", "-B", child_branch, f"origin/{child_branch}")
        else:
            checkout = self._git("checkout", "-b", child_branch, self.epic_branch)
        if checkout.returncode != 0:
            raise BatchError(f"Could not check out {child_branch}:\n{checkout.stderr}")

        loop = factory_loop.FactoryLoop(
            repo_root=self.repo_root,
            factory_dir=child_dir,
            issue_number=str(child),
            base_ref=self.epic_branch,
            branch=child_branch,
            max_repairs=self.max_repairs,
            resume_needs_info=resume_needs_info,
            initial_timeout=self.initial_timeout,
            repair_timeout=self.repair_timeout,
            codegraph_warmup=not self._batch_warmup_done,
        )
        self._batch_warmup_done = True
        code = loop.run()

        needs_info_file = child_dir / "needs-info.md"
        if needs_info_file.exists() and needs_info_file.stat().st_size > 0:
            questions = needs_info_file.read_text(encoding="utf-8", errors="replace")
            self.gh.comment(
                child,
                "Factory batch: sviluppo bloccato, servono ulteriori informazioni:\n\n"
                f"{questions[:4000]}\n\n"
                f"Quando hai risposto, riapplica la label `factory` sulla spec #{self.root}.",
            )
            self.gh.edit_labels(child, add=["needs-info"])
            return "needs-info"

        if code != 0:
            failure = child_dir / "failure-summary.md"
            detail = (
                failure.read_text(encoding="utf-8", errors="replace")
                if failure.exists()
                else "Factory loop failed without a summary."
            )
            self.gh.comment(
                child,
                f"Factory batch: esecuzione fallita su questo sotto-ticket.\n\n{detail[:3500]}",
            )
            self.gh.edit_labels(child, add=["factory-failed"])
            return "failed"

        if self._child_is_wip(child_branch):
            self.gh.comment(
                child,
                "Factory batch: il figlio ha un commit wip (lavoro incompleto dal "
                "tentativo precedente) e non viene integrato nell'epic.",
            )
            self.gh.edit_labels(child, add=["factory-failed"])
            return "failed"

        # Green child: integrate into the epic branch with a durable marker.
        checkout_epic = self._git("checkout", self.epic_branch)
        if checkout_epic.returncode != 0:
            raise BatchError(f"Could not return to {self.epic_branch}:\n{checkout_epic.stderr}")
        merge = self._git(
            "merge",
            "--no-ff",
            "-m",
            f"chore(factory): integrate issue #{child} into epic #{self.root}",
            "-m",
            f"Factory-Issue: #{child}",
            child_branch,
        )
        if merge.returncode != 0:
            self._git("merge", "--abort")
            raise BatchError(
                f"Integrating #{child} into {self.epic_branch} failed:\n"
                f"{merge.stdout}{merge.stderr}"
            )
        self._push_epic()
        self._git("push", "origin", "--delete", child_branch)
        self._git("branch", "-D", child_branch)
        self.gh.comment(
            child,
            f"Factory batch: implementazione integrata nel branch `{self.epic_branch}`. "
            f"La issue verrà chiusa dalla PR finale della spec #{self.root}.",
        )
        self.integrated.add(child)
        self.child_summaries.append(
            f"- #{child} {node.title}: integrated into `{self.epic_branch}`"
        )
        return "ok"

    def run_child_agent(self, child: int) -> int:
        """Run one planned child's agent loop locally without publishing."""
        try:
            self.graph = fetch_graph(self.root, self.gh)
            self._merge_origin_main()
            self.integrated = self._integrated_from_epic()
            resumable, needs_info_resume = self._resume_sets()
            action = plan_next(
                self.graph,
                self.integrated,
                resumable=resumable,
                resume_needs_info=needs_info_resume,
            )
            if action.kind not in ("start", "resume") or action.issue != child:
                raise BatchError(
                    f"Factory child #{child}: not the next planned action; refusing to run."
                )
            child_dir = self.factory_dir / "children" / str(child)
            child_dir.mkdir(parents=True, exist_ok=True)
            self.factory_dir = child_dir
            self.result_file = child_dir / "result.json"
            prepare_issue_context(child, child_dir, self.gh)
            child_branch = self._child_branch(child)
            remote_children = self._remote_child_branches()
            if child in remote_children:
                fetch = self._git(
                    "fetch", "origin", f"{child_branch}:refs/remotes/origin/{child_branch}"
                )
                if fetch.returncode != 0:
                    raise BatchError(f"Could not fetch {child_branch}:\n{fetch.stderr}")
                checkout = self._git("checkout", "-B", child_branch, f"origin/{child_branch}")
            else:
                checkout = self._git("checkout", "-b", child_branch, self.epic_branch)
            if checkout.returncode != 0:
                raise BatchError(f"Could not check out {child_branch}:\n{checkout.stderr}")
            loop = factory_loop.FactoryLoop(
                repo_root=self.repo_root,
                factory_dir=child_dir,
                issue_number=str(child),
                base_ref=self.epic_branch,
                branch=child_branch,
                max_repairs=self.max_repairs,
                resume_needs_info=action.resume_needs_info,
                initial_timeout=self.initial_timeout,
                repair_timeout=self.repair_timeout,
                codegraph_warmup=not self._batch_warmup_done,
                push_enabled=False,
            )
            self._batch_warmup_done = True
            return loop.run()
        except BatchError as exc:
            self._failure_summary(str(exc))
            self._write_result("failed", str(exc))
            print(f"::error::{exc}", file=sys.stderr)
            return 1

    def finish_gate(self) -> int:
        """Read-only full gate for a completed batch; writes result + summary."""
        try:
            self.graph = fetch_graph(self.root, self.gh)
            if not self.graph.order:
                message = f"Factory batch: la issue #{self.root} non ha sub-issue."
                self._failure_summary(message)
                self._write_result("failed", message)
                return 1
            self.integrated = self._integrated_from_epic()
            resumable, needs_info_resume = self._resume_sets()
            action = plan_next(
                self.graph,
                self.integrated,
                resumable=resumable,
                resume_needs_info=needs_info_resume,
            )
            if action.kind != "done":
                if action.kind == "cycle":
                    nodes_text = ", ".join(f"#{n}" for n in action.cycle_nodes)
                    message = f"Factory batch: ciclo di dipendenze rilevato tra {nodes_text}."
                elif action.kind == "wait":
                    waiting = ", ".join(f"#{n}" for n in action.waiting_blockers)
                    message = f"Factory batch in pausa: in attesa dei blocker ({waiting})."
                else:
                    message = (
                        "Factory batch in pausa: il piano non e' completo "
                        f"(prossimo passo: #{action.issue}, {action.kind})."
                    )
                self._failure_summary(message)
                self._write_result("failed", message)
                return 1
            self.child_summaries = [
                f"- #{number} {self.graph.nodes[number].title}: "
                f"integrated into `{self.epic_branch}`"
                for number in self.graph.order
                if number in self.integrated
            ]
            ok, summary = self._run_final_gate()
            if not ok:
                digest = self.factory_dir / "verify-failure.md"
                detail = (
                    digest.read_text(encoding="utf-8", errors="replace")
                    if digest.exists()
                    else summary
                )
                message = f"Factory batch final gate failed:\n{detail[:4000]}"
                self._failure_summary(message)
                self._write_result("failed", message)
                return 1
            verification_lines = [
                f"Batch epic #{self.root}: {len(self.integrated)} child issue(s) "
                f"integrated into `{self.epic_branch}`.",
                "",
                *self.child_summaries,
                "",
                "Final checks:",
                summary.strip(),
            ]
            self.factory_dir.mkdir(parents=True, exist_ok=True)
            (self.factory_dir / "verification.md").write_text(
                "\n".join(verification_lines) + "\n", encoding="utf-8"
            )
            summary_text = (
                f"Factory batch completed for spec #{self.root}: "
                f"integrated {', '.join(f'#{n}' for n in sorted(self.integrated))} "
                f"into `{self.epic_branch}`; final full gate passed."
            )
            (self.factory_dir / "agent-summary.md").write_text(
                summary_text + "\n", encoding="utf-8"
            )
            self._write_result("green")
            return 0
        except BatchError as exc:
            self._failure_summary(str(exc))
            self._write_result("failed", str(exc))
            print(f"::error::{exc}", file=sys.stderr)
            return 1

    def _run_final_gate(self) -> tuple[bool, str]:
        verify_script = self.repo_root / "backend" / "scripts" / "verify.py"
        summary = self.factory_dir / "final-verify-summary.md"
        digest = self.factory_dir / "verify-failure.md"
        log_dir = self.factory_dir / "batch-final"
        cmd = [
            sys.executable,
            str(verify_script),
            "--mode",
            "full",
            "--component",
            "all",
            "--digest-out",
            str(digest),
            "--summary-out",
            str(summary),
            "--log-dir",
            str(log_dir),
        ]
        result = _run(cmd, self.repo_root, timeout=2400, env=factory_loop.build_command_env())
        if result.stdout:
            print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
        if result.stderr:
            print(result.stderr, file=sys.stderr, flush=True)
        text = summary.read_text(encoding="utf-8") if summary.exists() else ""
        return result.returncode == 0, text

    def _finish_batch(self) -> int:
        if self._git_ok("rev-list", "--count", f"origin/{self.base_ref}..HEAD").strip() == "0":
            return self._pause_parent(
                f"Factory batch: nessuna sub-issue da integrare per la spec #{self.root}."
            )
        ok, summary = self._run_final_gate()
        if not ok:
            digest = self.factory_dir / "verify-failure.md"
            detail = (
                digest.read_text(encoding="utf-8", errors="replace") if digest.exists() else summary
            )
            return self._fail(f"Factory batch final gate failed:\n{detail[:4000]}")

        order = list(self.graph.order)
        verification_lines = [
            f"Batch epic #{self.root}: {len(self.integrated)} child issue(s) integrated "
            f"into `{self.epic_branch}`.",
            "",
            *self.child_summaries,
            "",
            "Final checks:",
            summary.strip(),
        ]
        self.factory_dir.mkdir(parents=True, exist_ok=True)
        (self.factory_dir / "verification.md").write_text(
            "\n".join(verification_lines) + "\n", encoding="utf-8"
        )
        closes = [f"Closes #{self.root}"] + [f"Closes #{number}" for number in order]
        (self.factory_dir / "closes-lines.txt").write_text(
            "\n".join(closes) + "\n", encoding="utf-8"
        )
        summary_text = (
            f"Factory batch completed for spec #{self.root}: "
            f"integrated {', '.join(f'#{number}' for number in sorted(self.integrated))} "
            f"into `{self.epic_branch}`; final full gate passed."
        )
        (self.factory_dir / "agent-summary.md").write_text(summary_text + "\n", encoding="utf-8")
        return self._finish(False, 0)

    def _pause_child_failure(self, child: int) -> int:
        failure = self.factory_dir / "children" / str(child) / "failure-summary.md"
        detail = failure.read_text(encoding="utf-8", errors="replace") if failure.exists() else ""
        self._failure_summary(f"Factory batch stopped on child #{child}.\n\n{detail[:4000]}")
        self.gh.comment(
            self.root,
            f"Factory batch in pausa: fallito il sotto-ticket #{child} "
            f"(dettagli in #{child}). Risolvi o riprova il figlio, poi "
            f"riapplica `factory` su questa spec.",
        )
        self.gh.edit_labels(self.root, remove=["factory"])
        return self._finish(True, 1)

    # ----------------------------------------------------------- workflow modes

    def plan(self) -> int:
        """Publish the batch map and emit ``tickets`` for the job matrix."""
        try:
            self.graph = fetch_graph(self.root, self.gh)
            if not self.graph.order:
                self._set_output("tickets", "[]")
                return self._pause_parent(
                    f"Factory batch: la issue #{self.root} non ha sub-issue da processare."
                )
            ref = self._epic_ref()
            self.integrated = self._integrated_from_epic(ref) if ref else set()
            resumable, needs_info_resume = self._resume_sets()
            self._publish_plan(
                build_batch_plan(
                    self.graph,
                    self.integrated,
                    resumable=resumable,
                    resume_needs_info=needs_info_resume,
                )
            )
            tickets, terminal = projected_order(
                self.graph,
                self.integrated,
                resumable=resumable,
                resume_needs_info=needs_info_resume,
            )
            # String items keep the reusable-workflow input (`type: string`) simple.
            self._set_output("tickets", json.dumps([str(number) for number in tickets]))
            if terminal.kind == "cycle":
                nodes_text = ", ".join(f"#{number}" for number in terminal.cycle_nodes)
                return self._fail(f"Factory batch: ciclo di dipendenze rilevato tra {nodes_text}.")
            if terminal.kind == "wait":
                waiting = ", ".join(f"#{number}" for number in terminal.waiting_blockers)
                suffix = waiting or "blocker aperti"
                return self._pause_parent(
                    f"Factory batch: in attesa dei blocker aperti ({suffix})."
                )
            self._set_output("blocked", "false")
            print(f"Factory batch tickets: {json.dumps(tickets)}", flush=True)
            return 0
        except BatchError as exc:
            self._set_output("tickets", "[]")
            return self._fail(str(exc))

    def decide_child(self, child: int) -> int:
        """Emit ``run=true`` only when ``child`` is the next planned action."""
        try:
            self.graph = fetch_graph(self.root, self.gh)
            self.integrated = self._integrated_from_epic()
            resumable, needs_info_resume = self._resume_sets()
            action = plan_next(
                self.graph,
                self.integrated,
                resumable=resumable,
                resume_needs_info=needs_info_resume,
            )
            run = action.kind in ("start", "resume") and action.issue == child
            if not run:
                next_text = (
                    f"#{action.issue} ({action.kind})" if action.issue is not None else action.kind
                )
                print(
                    f"Factory child #{child}: skipped; next planned action is {next_text}.",
                    flush=True,
                )
            self._set_output("run", "true" if run else "false")
            return 0
        except BatchError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            self._set_output("run", "false")
            return 1

    def run_child(self, child: int) -> int:
        """Run one planned child and integrate it into the epic branch."""
        try:
            self.graph = fetch_graph(self.root, self.gh)
            self._merge_origin_main()
            self.integrated = self._integrated_from_epic()
            resumable, needs_info_resume = self._resume_sets()
            action = plan_next(
                self.graph,
                self.integrated,
                resumable=resumable,
                resume_needs_info=needs_info_resume,
            )
            if action.kind not in ("start", "resume") or action.issue != child:
                print(
                    f"Factory child #{child}: not the next planned action; skipping.",
                    flush=True,
                )
                self._set_output("blocked", "false")
                return 0
            print(
                f"\n=== Batch child #{child} ({action.kind}, "
                f"resume_needs_info={action.resume_needs_info}) ===",
                flush=True,
            )
            outcome = self._run_child(child, resume_needs_info=action.resume_needs_info)
            if outcome == "needs-info":
                return self._pause_parent(
                    f"Factory batch: il sotto-ticket #{child} richiede chiarimenti "
                    f"(vedi #{child}). Rispondi lì e riapplica `factory` a questa spec.",
                    label="needs-info",
                )
            if outcome == "failed":
                return self._pause_child_failure(child)
            self._set_output("blocked", "false")
            return 0
        except BatchError as exc:
            return self._fail(str(exc))

    def finish(self) -> int:
        """Validate the plan is done, run the final full gate and prepare the PR."""
        try:
            self.graph = fetch_graph(self.root, self.gh)
            if not self.graph.order:
                return self._pause_parent(
                    f"Factory batch: la issue #{self.root} non ha sub-issue da processare."
                )
            self._merge_origin_main()
            self.integrated = self._integrated_from_epic()
            resumable, needs_info_resume = self._resume_sets()
            action = plan_next(
                self.graph,
                self.integrated,
                resumable=resumable,
                resume_needs_info=needs_info_resume,
            )
            if action.kind != "done":
                return self._incomplete_batch(action)
            self.child_summaries = [
                f"- #{number} {self.graph.nodes[number].title}: "
                f"integrated into `{self.epic_branch}`"
                for number in self.graph.order
                if number in self.integrated
            ]
            prepare_issue_context(self.root, self.factory_dir, self.gh)
            return self._finish_batch()
        except BatchError as exc:
            return self._fail(str(exc))

    def _incomplete_batch(self, action: Action) -> int:
        self._set_output("blocked", "true")
        if action.kind == "cycle":
            nodes_text = ", ".join(f"#{number}" for number in action.cycle_nodes)
            return self._fail(f"Factory batch: ciclo di dipendenze rilevato tra {nodes_text}.")
        if action.kind == "wait":
            waiting = ", ".join(f"#{number}" for number in action.waiting_blockers)
            message = f"Factory batch: in attesa dei blocker aperti ({waiting or 'aperti'})."
        elif action.issue is not None:
            message = (
                f"Factory batch in pausa: il piano non e' completo "
                f"(prossimo passo: #{action.issue}, {action.kind})."
            )
        else:
            message = "Factory batch in pausa: il piano non e' completo."
        labels = _labels_from_payload(self.gh.issue(self.root))
        if "factory" in labels:
            return self._pause_parent(message)
        print(f"{message} Riapplicare `factory` sulla spec per riprendere.", flush=True)
        return 0

    # -------------------------------------------------------------------- run

    def run(self) -> int:
        try:
            self.graph = fetch_graph(self.root, self.gh)
            if not self.graph.order:
                return self._pause_parent(
                    f"Factory batch: la issue #{self.root} non ha sub-issue da processare."
                )
            self._merge_origin_main()
            self._ensure_epic_published()
            self.integrated = self._integrated_from_epic()
            resumable, needs_info_resume = self._resume_sets()
            self._publish_plan(
                build_batch_plan(
                    self.graph,
                    self.integrated,
                    resumable=resumable,
                    resume_needs_info=needs_info_resume,
                )
            )
            while True:
                elapsed_minutes = (time.monotonic() - self.start_time) / 60.0
                if elapsed_minutes > self.max_minutes:
                    return self._pause_parent(
                        "Factory batch: limite tempo della run raggiunto; "
                        "la schedulazione riprenderà dal punto corrente."
                    )
                resumable, needs_info_resume = self._resume_sets()
                action = plan_next(
                    self.graph,
                    self.integrated,
                    resumable=resumable,
                    resume_needs_info=needs_info_resume,
                )
                if action.kind == "done":
                    return self._finish_batch()
                if action.kind == "cycle":
                    nodes_text = ", ".join(f"#{number}" for number in action.cycle_nodes)
                    return self._fail(
                        f"Factory batch: ciclo di dipendenze rilevato tra {nodes_text}."
                    )
                if action.kind == "wait":
                    waiting = ", ".join(f"#{number}" for number in action.waiting_blockers)
                    suffix = waiting or "blocker aperti"
                    return self._pause_parent(
                        f"Factory batch: in attesa dei blocker aperti ({suffix})."
                    )
                assert action.issue is not None
                child = action.issue
                print(
                    f"\n=== Batch child #{child} ({action.kind}, "
                    f"resume_needs_info={action.resume_needs_info}) ===",
                    flush=True,
                )
                outcome = self._run_child(
                    child,
                    resume_needs_info=action.resume_needs_info,
                )
                if outcome == "needs-info":
                    return self._pause_parent(
                        f"Factory batch: il sotto-ticket #{child} richiede chiarimenti "
                        f"(vedi #{child}). Rispondi lì e riapplica `factory` a questa spec.",
                        label="needs-info",
                    )
                if outcome == "failed":
                    return self._pause_child_failure(child)
                # Outcome "ok" continues the loop with the next child.
        except BatchError as exc:
            return self._fail(str(exc))


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spec-issue", type=int, required=True)
    parser.add_argument("--base-ref", default="main")
    parser.add_argument("--epic-branch", default="")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--factory-dir", type=Path, default=Path("/tmp/factory"))
    parser.add_argument(
        "--max-repairs",
        type=int,
        default=int(os.environ.get("MAX_REPAIR_ATTEMPTS", "2")),
    )
    parser.add_argument(
        "--max-minutes",
        type=int,
        default=int(os.environ.get("FACTORY_BATCH_MAX_MINUTES", "300")),
    )
    parser.add_argument(
        "--initial-timeout",
        type=int,
        default=int(os.environ.get("FACTORY_INITIAL_TIMEOUT_SECONDS", "1500")),
    )
    parser.add_argument(
        "--repair-timeout",
        type=int,
        default=int(os.environ.get("FACTORY_REPAIR_TIMEOUT_SECONDS", "900")),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="publish the batch plan only")
    mode.add_argument(
        "--decide-child",
        type=int,
        default=None,
        metavar="N",
        help="output run=true only when child N is the next planned action",
    )
    mode.add_argument(
        "--child",
        type=int,
        default=None,
        metavar="N",
        help="run exactly one planned child and integrate it into the epic branch",
    )
    mode.add_argument(
        "--finish",
        action="store_true",
        help="verify the plan is done, run the final full gate and prepare the PR",
    )
    mode.add_argument(
        "--child-agent",
        type=int,
        default=None,
        metavar="N",
        help="run one child's agent loop locally without publishing",
    )
    mode.add_argument(
        "--finish-gate",
        action="store_true",
        help="read-only full gate for a completed batch",
    )
    args = parser.parse_args(argv)
    runner = BatchRunner(
        repo_root=args.repo_root,
        factory_dir=args.factory_dir,
        spec_issue=args.spec_issue,
        base_ref=args.base_ref,
        epic_branch=args.epic_branch,
        max_repairs=args.max_repairs,
        max_minutes=args.max_minutes,
        initial_timeout=args.initial_timeout,
        repair_timeout=args.repair_timeout,
    )
    if args.plan:
        return runner.plan()
    if args.decide_child is not None:
        return runner.decide_child(args.decide_child)
    if args.child is not None:
        return runner.run_child(args.child)
    if args.finish:
        return runner.finish()
    if args.child_agent is not None:
        runner.push_enabled = False
        return runner.run_child_agent(args.child_agent)
    if args.finish_gate:
        runner.push_enabled = False
        return runner.finish_gate()
    return runner.run()


if __name__ == "__main__":
    sys.exit(main())
