#!/usr/bin/env python3
"""Trusted publish step of the factory.

Runs from ``main`` with write credentials and treats the agent job artifact as
untrusted input: it verifies the git bundle, rejects denylisted paths and
non-descending updates, rebuilds the issue context from GitHub, re-runs the
plan/acceptance check with the ``main`` copy of ``factory_result_check.py``,
and only then pushes and opens the pull request, posts questions, or reports a
failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

try:
    from scripts import factory_loop, factory_policy
except ImportError:
    import factory_loop  # type: ignore[no-redef]
    import factory_policy  # type: ignore[no-redef]

ALLOWED_STATUSES = ("green", "needs-info", "failed", "wip")
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
CLOSING_RE = re.compile(
    r"(?i)\b(closes?|closed|fix(?:e[sd])?|resolves?|resolved)(\s+)(#\d+)"
)
PR_HEADINGS = ("## Summary", "## Evidence", "## Merge Danger")
MAX_PR_BODY = 8000
MAX_AGENT_SUMMARY = 4000
MAX_NEEDS_INFO = 4000
MAX_FAILURE = 2500
MAX_VERIFICATION = 6000
MAX_ACCEPTANCE = 20000
MAX_RESULT_JSON = 65536
MAX_ISSUE_TEXT = 60000


class PublishError(RuntimeError):
    """Trust-boundary or git violation that must block publishing."""


def neutralize_closing_words(text: str) -> str:
    """Make agent-written Closes/Fixes/Resolves lines non-closing for GitHub."""
    return CLOSING_RE.sub(r"\1\2(issue \3)", text)


def bounded(text: str, limit: int) -> str:
    """Sanitize agent text and cap its length."""
    return neutralize_closing_words(text[:limit])


def _comment_allowed(comment: dict[str, Any]) -> bool:
    association = str(comment.get("authorAssociation") or "").upper()
    if association in TRUSTED_ASSOCIATIONS:
        return True
    author = comment.get("author") or {}
    login = author.get("login") if isinstance(author, dict) else None
    return login == "github-actions"


def _git(
    repo_root: Path,
    *args: str,
    check: bool = False,
    use_auth: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = factory_loop.git_auth_env() if use_auth else factory_loop.build_command_env()
    result = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if check and result.returncode != 0:
        raise PublishError(
            f"git {' '.join(args)} failed:\n{result.stdout}{result.stderr}"
        )
    return result


def read_result(artifact_dir: Path) -> tuple[str, str]:
    """Read the untrusted result.json; anything invalid becomes ``failed``."""
    path = artifact_dir / "result.json"
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")[:MAX_RESULT_JSON]
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        return "failed", f"result.json unreadable: {exc}"
    if not isinstance(data, dict):
        return "failed", "result.json is not an object"
    status = str(data.get("status") or "failed")
    if status not in ALLOWED_STATUSES:
        return "failed", f"unknown status: {status}"
    message = str(data.get("message") or "")[:2000]
    return status, message


def bundle_refs(repo_root: Path, bundle_path: Path) -> list[str]:
    result = _git(repo_root, "bundle", "list-heads", str(bundle_path), use_auth=False)
    if result.returncode != 0:
        raise PublishError(f"Invalid git bundle: {result.stderr.strip()}")
    refs: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2:
            refs.append(parts[1])
    return refs


def validate_bundle(
    repo_root: Path,
    bundle_path: Path,
    *,
    expected_branch: str,
    deny_base_ref: str,
    remote_ref: Optional[str] = None,
) -> str:
    """Verify the bundle and return the incoming commit SHA.

    Rejects unexpected refs, non-descending updates and denylisted diffs.
    """
    if not bundle_path.is_file():
        raise PublishError("branch bundle missing from artifact")
    expected_ref = f"refs/heads/{expected_branch}"
    refs = bundle_refs(repo_root, bundle_path)
    if refs != [expected_ref]:
        raise PublishError(
            f"Unexpected bundle refs: expected only {expected_ref}, got {refs}"
        )
    verify = _git(repo_root, "bundle", "verify", str(bundle_path), use_auth=False)
    if verify.returncode != 0:
        raise PublishError(f"git bundle verify failed: {verify.stderr.strip()}")
    fetch_ref = f"refs/factory/incoming/{expected_branch.replace('/', '-')}"
    fetch = _git(
        repo_root,
        "fetch",
        "--no-tags",
        "--force",
        str(bundle_path),
        f"{expected_ref}:{fetch_ref}",
    )
    if fetch.returncode != 0:
        raise PublishError(f"Could not fetch bundle: {fetch.stderr.strip()}")
    head = _git(repo_root, "rev-parse", fetch_ref, check=True).stdout.strip()
    if remote_ref:
        ancestor = _git(
            repo_root, "merge-base", "--is-ancestor", remote_ref, head, use_auth=False
        )
        if ancestor.returncode != 0:
            raise PublishError(
                f"Remote branch {remote_ref} is not an ancestor of the incoming commit"
            )
    base = _git(repo_root, "rev-parse", deny_base_ref, check=True).stdout.strip()
    merge_base = _git(repo_root, "merge-base", base, head, use_auth=False)
    if merge_base.returncode != 0:
        raise PublishError("Incoming commit has no merge base with the base branch")
    diff = _git(
        repo_root,
        "diff",
        "--name-only",
        merge_base.stdout.strip(),
        head,
        use_auth=False,
    )
    if diff.returncode != 0:
        raise PublishError(f"Could not diff incoming commit: {diff.stderr.strip()}")
    changed = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    denied = factory_policy.denied_paths(changed)
    if denied:
        raise PublishError(
            "Incoming branch touches denylisted paths: " + ", ".join(denied)
        )
    return head


@dataclass(frozen=True)
class PublishContext:
    kind: str  # "issue" | "child" | "epic"
    repo_root: Path
    artifact_dir: Path
    issue_number: int
    base_ref: str
    branch: str
    spec_issue: Optional[int] = None
    epic_branch: str = ""
    run_url: str = ""


class Publisher:
    """Apply the trusted publish policy for one factory result."""

    def __init__(self, ctx: PublishContext) -> None:
        self.ctx = ctx
        self.repo_root = ctx.repo_root
        self.repo = (
            os.environ.get("GH_REPO")
            or os.environ.get("GITHUB_REPOSITORY")
            or ""
        )

    # ------------------------------------------------------------- helpers

    def _git(self, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        return _git(self.repo_root, *args, check=check)

    def _gh(
        self, *args: str, input_text: Optional[str] = None
    ) -> subprocess.CompletedProcess[str]:
        # The publish job is the trusted writer and needs GH_TOKEN.
        return subprocess.run(
            ["gh", *args],
            cwd=self.repo_root,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            env=dict(os.environ),
        )

    def _artifact_text(self, name: str, limit: int) -> str:
        path = self.ctx.artifact_dir / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return bounded(text, limit)

    def _issue_view(self, number: int) -> dict[str, Any]:
        result = self._gh(
            "issue",
            "view",
            str(number),
            "--json",
            "number,title,body,labels,comments",
        )
        if result.returncode != 0:
            raise PublishError(f"gh issue view #{number} failed: {result.stderr.strip()}")
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise PublishError(f"Invalid issue JSON for #{number}: {exc}") from exc
        if not isinstance(data, dict):
            raise PublishError(f"Issue #{number} payload is not an object")
        return data

    def _issue_texts(self, number: int) -> tuple[str, str, str]:
        """Rebuild trusted issue body/spec/title from GitHub."""
        data = self._issue_view(number)
        title = str(data.get("title") or "")[:300]
        body = str(data.get("body") or "")[:MAX_ISSUE_TEXT]
        comments = data.get("comments") or []
        spec_comments: list[str] = []
        if isinstance(comments, list):
            for comment in comments:
                if not isinstance(comment, dict) or not _comment_allowed(comment):
                    continue
                comment_body = str(comment.get("body") or "")[:MAX_ISSUE_TEXT]
                author = comment.get("author") or {}
                login = author.get("login") if isinstance(author, dict) else None
                if login != "github-actions":
                    spec_comments.append(f"- {comment_body}")
        spec = f"## Issue\n**#{number} - {title}**\n\n{body}"
        if spec_comments:
            spec += "\n\n### Issue comments\n\n" + "\n".join(spec_comments)
        return body, spec, title

    def _closes_lines(self) -> list[str]:
        if self.ctx.kind == "epic":
            try:
                from scripts import factory_batch
            except ImportError:
                import factory_batch  # type: ignore[no-redef]
            graph = factory_batch.fetch_graph(
                self.ctx.issue_number, factory_batch.GitHub(self.repo_root)
            )
            numbers = [self.ctx.issue_number, *graph.order]
        else:
            numbers = [self.ctx.issue_number]
        return [f"Closes #{number}" for number in numbers]

    # ------------------------------------------------------ git / worktree

    def _fetch_remote_branch(self, branch: str) -> Optional[str]:
        probe = self._git("ls-remote", "--heads", "origin", branch)
        if probe.returncode != 0 or not probe.stdout.strip():
            return None
        fetch = self._git(
            "fetch", "origin", f"{branch}:refs/remotes/origin/{branch}"
        )
        if fetch.returncode != 0:
            raise PublishError(f"Could not fetch origin/{branch}: {fetch.stderr.strip()}")
        return f"refs/remotes/origin/{branch}"

    def _prepare_bundle(self, expected_branch: str, deny_base: str) -> Optional[str]:
        bundle = self.ctx.artifact_dir / "branch.bundle"
        if not bundle.exists():
            return None
        remote_ref = self._fetch_remote_branch(expected_branch)
        return validate_bundle(
            self.repo_root,
            bundle,
            expected_branch=expected_branch,
            deny_base_ref=deny_base,
            remote_ref=remote_ref,
        )

    def _add_worktree(self, revision: str, worktree: Path) -> None:
        result = self._git("worktree", "add", "--detach", str(worktree), revision)
        if result.returncode != 0:
            raise PublishError(f"Could not create worktree: {result.stderr.strip()}")

    def _merge_base_if_needed(self, worktree: Path, base_ref: str) -> None:
        ancestor = _git(
            worktree,
            "merge-base",
            "--is-ancestor",
            f"origin/{base_ref}",
            "HEAD",
            use_auth=False,
        )
        if ancestor.returncode == 0:
            return
        merge = _git(worktree, "merge", "--no-edit", f"origin/{base_ref}")
        if merge.returncode != 0:
            _git(worktree, "merge", "--abort", use_auth=False)
            raise PublishError(
                f"Could not merge origin/{base_ref} into the branch:\n"
                f"{merge.stdout}{merge.stderr}"
            )

    def _push_head(self, worktree: Path, branch: str) -> str:
        sha = _git(worktree, "rev-parse", "HEAD", check=True).stdout.strip()
        push = self._git("push", "origin", f"{sha}:refs/heads/{branch}")
        if push.returncode != 0:
            raise PublishError(
                f"Could not push {branch}:\n{push.stdout}{push.stderr}"
            )
        return sha

    def _run_result_check(self, worktree: Path, base_ref: str, issue_number: int) -> str:
        body, issue_spec, _ = self._issue_texts(issue_number)
        acceptance_text = self._artifact_text("acceptance.md", MAX_ACCEPTANCE)
        with tempfile.TemporaryDirectory(prefix="factory-check-") as tmp:
            tmp_dir = Path(tmp)
            body_path = tmp_dir / "issue-body.md"
            spec_path = tmp_dir / "issue-spec.md"
            acceptance_path = tmp_dir / "acceptance.md"
            body_path.write_text(body, encoding="utf-8")
            spec_path.write_text(issue_spec, encoding="utf-8")
            if acceptance_text:
                acceptance_path.write_text(acceptance_text, encoding="utf-8")
            script = self.repo_root / "backend" / "scripts" / "factory_result_check.py"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--issue-body",
                    str(body_path),
                    "--issue-spec",
                    str(spec_path),
                    "--acceptance",
                    str(acceptance_path),
                    "--base-ref",
                    base_ref,
                ],
                cwd=worktree,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=factory_loop.build_command_env(),
            )
            checked_spec = spec_path.read_text(encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise PublishError(
                "Plan/acceptance check failed with main scripts:\n"
                f"{(result.stdout + result.stderr)[-3000:]}"
            )
        return checked_spec

    def _build_pr_body(self, worktree: Path, issue_spec: str, closes: list[str]) -> str:
        agent_body = self._artifact_text("pr-body.md", MAX_PR_BODY)
        has_headings = all(
            re.search(rf"^{re.escape(h)}\s*$", agent_body, flags=re.MULTILINE)
            for h in PR_HEADINGS
        )
        if has_headings:
            agent_section = agent_body
        else:
            summary = self._artifact_text("agent-summary.md", MAX_AGENT_SUMMARY)
            if not summary.strip():
                summary = "_OpenCode completed without a written summary._"
            agent_section = (
                "## Summary\n\n"
                f"{summary}\n\n"
                "## Evidence\n\n"
                "- Workflow verification gate passed; see the run link below.\n\n"
                "## Merge Danger\n\n"
                "**Door:** two-way\n\n"
                f"**Blast Radius:** scoped to issue #{self.ctx.issue_number}\n"
            )
        changed = _git(
            worktree,
            "diff",
            "--name-only",
            f"origin/{self.ctx.base_ref}...HEAD",
            use_auth=False,
        ).stdout.splitlines()
        shortstat = _git(
            worktree,
            "diff",
            "--shortstat",
            f"origin/{self.ctx.base_ref}...HEAD",
            use_auth=False,
        ).stdout.strip()
        commits = _git(
            worktree,
            "log",
            "--reverse",
            "--oneline",
            f"origin/{self.ctx.base_ref}..HEAD",
            use_auth=False,
        ).stdout.splitlines()
        verification = self._artifact_text("verification.md", MAX_VERIFICATION)
        lines: list[str] = [*closes, "", issue_spec, "", agent_section, "", "---", ""]
        lines += ["### Changed files", ""]
        lines += [f"- {path}" for path in changed] or ["- _none_"]
        lines += ["", f"Diff: {shortstat}", "", "### Commits", ""]
        lines += [f"- {line}" for line in commits] or ["- _none_"]
        lines += ["", "### Verification (workflow)", ""]
        if verification.strip():
            lines.append(verification)
        lines.append(f"- Workflow run: {self.ctx.run_url}")
        lines += [
            "",
            "<sub>Generated by the `factory` workflow. The Issue section is "
            "verbatim from GitHub; agent sections follow the `pr` skill.</sub>",
        ]
        return "\n".join(lines) + "\n"

    def _open_pr(self, branch: str, title: str, body: str) -> str:
        body_path = Path(tempfile.mkdtemp(prefix="factory-pr-")) / "body.md"
        body_path.write_text(body, encoding="utf-8")
        listed = self._gh(
            "pr", "list", "--head", branch, "--state", "open", "--json", "url",
            "--jq", ".[0].url // empty",
        )
        pr_url = listed.stdout.strip() if listed.returncode == 0 else ""
        attempt = 1
        while not pr_url and attempt <= 3:
            created = self._gh(
                "pr",
                "create",
                "--base",
                self.ctx.base_ref,
                "--head",
                branch,
                "--title",
                title,
                "--body-file",
                str(body_path),
            )
            if created.returncode == 0:
                pr_url = created.stdout.strip()
                break
            print(
                f"gh pr create failed (attempt {attempt}/3): {created.stderr.strip()}",
                file=sys.stderr,
                flush=True,
            )
            listed = self._gh(
                "pr", "list", "--head", branch, "--state", "open", "--json", "url",
                "--jq", ".[0].url // empty",
            )
            pr_url = listed.stdout.strip() if listed.returncode == 0 else ""
            if not pr_url and attempt < 3:
                time.sleep(attempt * 15)
            attempt += 1
        if not pr_url:
            raise PublishError(
                f"Could not open pull request for {branch} after 3 attempts"
            )
        return pr_url

    # ----------------------------------------------------------- actions

    def _post_needs_info(self, issue_number: int) -> None:
        questions = self._artifact_text("needs-info.md", MAX_NEEDS_INFO)
        body = (
            "Factory: sviluppo bloccato, servono ulteriori informazioni:\n\n"
            f"{questions}\n\n"
            "Quando hai risposto, riapplica la label `factory` per riprendere "
            "dal branch corrente."
        )
        self._gh("issue", "comment", str(issue_number), "--body", body)
        self._gh(
            "issue",
            "edit",
            str(issue_number),
            "--remove-label",
            "factory",
            "--add-label",
            "needs-info",
        )

    def _mark_failure(self, issue_number: int, reason: str, branch: str) -> None:
        summary = self._artifact_text("failure-summary.md", MAX_FAILURE)
        if reason:
            summary = (reason + "\n\n" + summary).strip()
        ref = self._gh(
            "api", f"repos/{self.repo}/git/ref/heads/{branch}"
        )
        if ref.returncode == 0:
            branch_message = (
                f"Factory: esecuzione fallita. Il branch `{branch}` è stato conservato: "
                "riapplica la label `factory` per riprendere da dove era rimasto."
            )
        else:
            branch_message = (
                f"Factory: esecuzione fallita. Nessun commit è stato salvato sul branch "
                f"remoto `{branch}`."
            )
        body = (
            f"{branch_message}\n\nDettagli nel run: {self.ctx.run_url}\n\n"
            f"---\n\n{summary}"
        )
        self._gh("issue", "edit", str(issue_number), "--add-label", "factory-failed")
        self._gh("issue", "comment", str(issue_number), "--body", body)

    def _pause_parent(self, message: str, *, label: Optional[str] = None) -> None:
        root = self.ctx.spec_issue
        if root is None:
            return
        self._gh("issue", "comment", str(root), "--body", message)
        args = ["issue", "edit", str(root), "--remove-label", "factory"]
        if label:
            args += ["--add-label", label]
        self._gh(*args)

    # ------------------------------------------------------------- flows

    def _publish_single_green(self, head: str) -> int:
        _, _, title = self._issue_texts(self.ctx.issue_number)
        with tempfile.TemporaryDirectory(prefix="factory-publish-") as tmp:
            worktree = Path(tmp) / "wt"
            self._add_worktree(head, worktree)
            self._merge_base_if_needed(worktree, self.ctx.base_ref)
            issue_spec = self._run_result_check(
                worktree, self.ctx.base_ref, self.ctx.issue_number
            )
            body = self._build_pr_body(worktree, issue_spec, self._closes_lines())
            self._push_head(worktree, self.ctx.branch)
        pr_url = self._open_pr(self.ctx.branch, f"Implement #{self.ctx.issue_number}: {title}", body)
        self._gh(
            "issue",
            "comment",
            str(self.ctx.issue_number),
            "--body",
            f"Factory: PR aperta — {pr_url}",
        )
        return 0

    def _publish_child_green(self, head: str) -> int:
        epic = self.ctx.epic_branch
        if not epic:
            raise PublishError("epic branch not configured for child publish")
        remote_ref = self._fetch_remote_branch(epic)
        if remote_ref is None:
            base_sha = self._git(
                "rev-parse", f"origin/{self.ctx.base_ref}", check=True
            ).stdout.strip()
            self._git(
                "update-ref", f"refs/remotes/origin/{epic}", base_sha, check=True
            )
            epic_base = f"origin/{epic}"
        else:
            epic_base = remote_ref
        with tempfile.TemporaryDirectory(prefix="factory-child-") as tmp:
            worktree = Path(tmp) / "wt"
            self._add_worktree(epic_base, worktree)
            self._merge_base_if_needed(worktree, self.ctx.base_ref)
            merge = _git(
                worktree,
                "merge",
                "--no-ff",
                "-m",
                f"chore(factory): integrate issue #{self.ctx.issue_number} "
                f"into epic #{self.ctx.spec_issue}",
                "-m",
                f"Factory-Issue: #{self.ctx.issue_number}",
                head,
            )
            if merge.returncode != 0:
                _git(worktree, "merge", "--abort", use_auth=False)
                raise PublishError(
                    f"Integrating #{self.ctx.issue_number} into {epic} failed:\n"
                    f"{merge.stdout}{merge.stderr}"
                )
            self._run_result_check(worktree, epic, self.ctx.issue_number)
            self._push_head(worktree, epic)
        self._git("push", "origin", "--delete", self.ctx.branch)
        self._gh(
            "issue",
            "comment",
            str(self.ctx.issue_number),
            "--body",
            f"Factory batch: implementazione integrata nel branch `{epic}`. "
            f"La issue verrà chiusa dalla PR finale della spec #{self.ctx.spec_issue}.",
        )
        return 0

    def _publish_epic_green(self) -> int:
        epic = self.ctx.epic_branch or self.ctx.branch
        remote_ref = self._fetch_remote_branch(epic)
        if remote_ref is None:
            raise PublishError(f"Epic branch {epic} does not exist on origin")
        base = self._git("rev-parse", f"origin/{self.ctx.base_ref}", check=True).stdout.strip()
        head = self._git("rev-parse", remote_ref, check=True).stdout.strip()
        merge_base = self._git("merge-base", base, head, check=False)
        if merge_base.returncode != 0:
            raise PublishError("Epic branch has no merge base with base branch")
        diff = self._git(
            "diff", "--name-only", merge_base.stdout.strip(), head
        )
        denied = factory_policy.denied_paths(
            [line.strip() for line in diff.stdout.splitlines() if line.strip()]
        )
        if denied:
            raise PublishError(
                "Epic branch touches denylisted paths: " + ", ".join(denied)
            )
        _, issue_spec, title = self._issue_texts(self.ctx.issue_number)
        with tempfile.TemporaryDirectory(prefix="factory-epic-") as tmp:
            worktree = Path(tmp) / "wt"
            self._add_worktree(head, worktree)
            self._merge_base_if_needed(worktree, self.ctx.base_ref)
            body = self._build_pr_body(worktree, issue_spec, self._closes_lines())
            self._push_head(worktree, epic)
        pr_url = self._open_pr(epic, f"Implement #{self.ctx.issue_number}: {title}", body)
        self._gh(
            "issue",
            "comment",
            str(self.ctx.issue_number),
            "--body",
            f"Factory: PR aperta — {pr_url}",
        )
        return 0

    def run(self) -> int:
        status, message = read_result(self.ctx.artifact_dir)
        kind = self.ctx.kind

        if kind == "epic":
            if status != "green":
                self._mark_epic_failure(message)
                return 1
            try:
                return self._publish_epic_green()
            except PublishError as exc:
                self._mark_epic_failure(str(exc))
                return 1

        expected_branch = self.ctx.branch
        deny_base = f"origin/{self.ctx.base_ref}"
        head: Optional[str] = None
        bundle_error = ""
        try:
            head = self._prepare_bundle(expected_branch, deny_base)
        except PublishError as exc:
            bundle_error = str(exc)
            status = "failed"

        if status == "green":
            if head is None:
                self._mark_failure(
                    self.ctx.issue_number,
                    bundle_error or "result.json is green but no branch bundle exists",
                    self.ctx.branch,
                )
                if kind == "child":
                    self._pause_parent_child_failure(self.ctx.issue_number)
                return 1
            try:
                if kind == "child":
                    return self._publish_child_green(head)
                return self._publish_single_green(head)
            except PublishError as exc:
                self._mark_failure(self.ctx.issue_number, str(exc), self.ctx.branch)
                if kind == "child":
                    self._pause_parent_child_failure(self.ctx.issue_number)
                return 1

        if status == "needs-info":
            if head is not None:
                try:
                    self._push_only(head, expected_branch)
                except PublishError as exc:
                    self._mark_failure(
                        self.ctx.issue_number, str(exc), self.ctx.branch
                    )
                    return 1
            self._post_needs_info(self.ctx.issue_number)
            if kind == "child":
                self._pause_parent(
                    f"Factory batch: il sotto-ticket #{self.ctx.issue_number} richiede "
                    f"chiarimenti (vedi #{self.ctx.issue_number}). Rispondi lì e "
                    "riapplica `factory` a questa spec.",
                    label="needs-info",
                )
            return 0

        # failed / wip
        if head is not None and not bundle_error:
            try:
                self._push_only(head, expected_branch)
            except PublishError as exc:
                bundle_error = str(exc)
        reason = bundle_error or message or (
            "Tentativo interrotto: lavoro parziale salvato come commit wip."
            if status == "wip"
            else "Esecuzione factory fallita."
        )
        self._mark_failure(self.ctx.issue_number, reason, self.ctx.branch)
        if kind == "child":
            self._pause_parent_child_failure(self.ctx.issue_number)
        return 1

    def _push_only(self, head: str, branch: str) -> None:
        push = self._git("push", "origin", f"{head}:refs/heads/{branch}")
        if push.returncode != 0:
            raise PublishError(f"Could not push {branch}: {push.stderr.strip()}")

    def _pause_parent_child_failure(self, child: int) -> None:
        self._pause_parent(
            f"Factory batch in pausa: fallito il sotto-ticket #{child} "
            f"(dettagli in #{child}). Risolvi o riprova il figlio, poi riapplica "
            "`factory` su questa spec."
        )

    def _mark_epic_failure(self, message: str) -> None:
        root = self.ctx.issue_number
        epic = self.ctx.epic_branch or self.ctx.branch
        self._mark_failure(root, message, epic)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kind", choices=["issue", "child", "epic"], required=True)
    parser.add_argument("--issue-number", type=int, required=True)
    parser.add_argument("--base-ref", default="main")
    parser.add_argument("--branch", required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--spec-issue", type=int, default=None)
    parser.add_argument("--epic-branch", default="")
    parser.add_argument(
        "--run-url",
        default=(
            f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
            f"{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/"
            f"{os.environ.get('GITHUB_RUN_ID', '')}"
        ),
    )
    args = parser.parse_args(argv)
    ctx = PublishContext(
        kind=args.kind,
        repo_root=args.repo_root.resolve(),
        artifact_dir=args.artifact_dir,
        issue_number=args.issue_number,
        base_ref=args.base_ref,
        branch=args.branch,
        spec_issue=args.spec_issue,
        epic_branch=args.epic_branch,
        run_url=args.run_url,
    )
    try:
        return Publisher(ctx).run()
    except PublishError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
