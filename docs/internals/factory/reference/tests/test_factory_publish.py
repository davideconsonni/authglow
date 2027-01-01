"""Trust-boundary tests for the factory publish job."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.factory import git as factory_git
from scripts.factory import publish as factory_publish


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _repo(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "factory@example.test")
    git("config", "user.name", "Factory Test")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    for relative, content in (files or {}).items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def _branch_bundle(
    tmp_path: Path,
    repo: Path,
    branch: str,
    files: dict[str, str],
    *,
    extra_ref: str | None = None,
) -> Path:
    _git(repo, "checkout", "-q", "-b", branch)
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "work")
    refs = [f"refs/heads/{branch}"]
    if extra_ref:
        _git(repo, "branch", extra_ref)
        refs.append(f"refs/heads/{extra_ref}")
    bundle = tmp_path / f"{branch.replace('/', '-')}.bundle"
    _git(
        repo,
        "bundle",
        "create",
        str(bundle),
        *refs,
        "^refs/remotes/origin/main",
    )
    return bundle


def test_bundle_with_denylisted_path_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    bundle = _branch_bundle(
        tmp_path,
        repo,
        "factory/issue-1",
        {"backend/scripts/verify.py": "# tampered\n"},
    )

    with pytest.raises(factory_publish.PublishError, match="denylisted"):
        factory_publish.validate_bundle(
            repo,
            bundle,
            expected_branch="factory/issue-1",
            deny_base_ref="origin/main",
        )


def _bundle_branch(tmp_path: Path, repo: Path, branch: str) -> Path:
    bundle = tmp_path / f"{branch.replace('/', '-')}.bundle"
    _git(
        repo,
        "bundle",
        "create",
        str(bundle),
        f"refs/heads/{branch}",
        "^refs/remotes/origin/main",
    )
    return bundle


def test_bundle_with_renamed_denylisted_path_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"backend/scripts/verify.py": "# gate\n"})
    _git(repo, "checkout", "-q", "-b", "factory/issue-1")
    _git(repo, "mv", "backend/scripts/verify.py", "backend/old_gate.py")
    _git(repo, "commit", "-q", "-m", "rename gate")
    bundle = _bundle_branch(tmp_path, repo, "factory/issue-1")

    with pytest.raises(factory_publish.PublishError, match="denylisted"):
        factory_publish.validate_bundle(
            repo,
            bundle,
            expected_branch="factory/issue-1",
            deny_base_ref="origin/main",
        )


def test_bundle_with_non_ascii_denylisted_path_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    bundle = _branch_bundle(
        tmp_path,
        repo,
        "factory/issue-1",
        {".opencode/agents/perché.md": "agent\n"},
    )

    with pytest.raises(factory_publish.PublishError, match="denylisted"):
        factory_publish.validate_bundle(
            repo,
            bundle,
            expected_branch="factory/issue-1",
            deny_base_ref="origin/main",
        )


def _epic_repo(tmp_path: Path, case: str) -> Path:
    base_files = {"backend/scripts/verify.py": "# gate\n"} if case == "rename" else None
    repo = _repo(tmp_path, base_files)
    _git(repo, "checkout", "-q", "-b", "factory/epic-1")
    if case == "rename":
        _git(repo, "mv", "backend/scripts/verify.py", "backend/old_gate.py")
    else:
        target = repo / ".opencode/agents/perché.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("agent\n", encoding="utf-8")
        _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "work")
    _git(repo, "update-ref", "refs/remotes/origin/factory/epic-1", "HEAD")
    return repo


@pytest.mark.parametrize("case", ["rename", "non-ascii"])
def test_epic_denylist_rejects_renamed_and_non_ascii_paths(
    tmp_path: Path, case: str
) -> None:
    repo = _epic_repo(tmp_path, case)
    artifact = tmp_path / "epic-artifact"
    artifact.mkdir()
    ctx = factory_publish.PublishContext(
        kind="epic",
        repo_root=repo,
        artifact_dir=artifact,
        issue_number=1,
        base_ref="main",
        branch="factory/epic-1",
        epic_branch="factory/epic-1",
        run_url="https://example.test/run/1",
    )
    pub = factory_publish.Publisher(ctx)
    pub._fetch_remote_branch = lambda branch: "refs/remotes/origin/factory/epic-1"  # type: ignore[method-assign]

    with pytest.raises(factory_publish.PublishError, match="denylisted"):
        pub._publish_epic_green()


@pytest.mark.parametrize("case", ["rename", "non-ascii"])
def test_protected_changes_rejects_renamed_and_non_ascii_paths(
    tmp_path: Path, case: str
) -> None:
    repo = _epic_repo(tmp_path, case)

    def git_fn(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=False
        )

    assert factory_git.protected_changes(git_fn, "main")


def test_bundle_with_unexpected_ref_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    bundle = _branch_bundle(
        tmp_path,
        repo,
        "factory/issue-1",
        {"feature.py": "print('ok')\n"},
        extra_ref="refs/heads/evil",
    )

    with pytest.raises(factory_publish.PublishError, match="Unexpected bundle refs"):
        factory_publish.validate_bundle(
            repo,
            bundle,
            expected_branch="factory/issue-1",
            deny_base_ref="origin/main",
        )


def test_bundle_that_does_not_descend_remote_branch_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    bundle = _branch_bundle(
        tmp_path,
        repo,
        "factory/issue-1",
        {"feature.py": "print('ok')\n"},
    )
    _git(repo, "checkout", "-q", "main")
    _git(repo, "checkout", "-q", "-b", "remote-only")
    (repo / "other.py").write_text("remote\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "remote work")
    _git(repo, "update-ref", "refs/remotes/origin/factory/issue-1", "HEAD")

    with pytest.raises(factory_publish.PublishError, match="not an ancestor"):
        factory_publish.validate_bundle(
            repo,
            bundle,
            expected_branch="factory/issue-1",
            deny_base_ref="origin/main",
            remote_ref="refs/remotes/origin/factory/issue-1",
        )


def test_neutralizes_agent_closing_words() -> None:
    text = "Fixes #12 and closes #34.\nCloses #56\nResolved #78\n"
    sanitized = factory_publish.neutralize_closing_words(text)
    assert not factory_publish.CLOSING_RE.search(sanitized)
    assert "Fixes (issue #12)" in sanitized
    assert "Closes (issue #56)" in sanitized


def test_pr_body_labels_agent_verification_as_untrusted(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    artifact = tmp_path / "artifact"
    artifact.mkdir()
    (artifact / "verification.md").write_text("- gate output\n", encoding="utf-8")
    pub = factory_publish.Publisher(
        factory_publish.PublishContext(
            kind="issue",
            repo_root=repo,
            artifact_dir=artifact,
            issue_number=1,
            base_ref="main",
            branch="factory/issue-1",
            run_url="https://example.test/run/1",
        )
    )

    body = pub._build_pr_body(repo, "spec", ["Closes #1"])

    assert "### Verification (agent job, non verificata da publish)" in body
    assert "### Verification (workflow)" not in body
    assert "check CI della PR" in body


def _publisher(
    tmp_path: Path, status: str, *, kind: str = "issue"
) -> tuple[factory_publish.Publisher, list[object]]:
    artifact = tmp_path / "artifact"
    artifact.mkdir(parents=True)
    (artifact / "result.json").write_text(
        json.dumps({"status": status, "message": "detail"}), encoding="utf-8"
    )
    ctx = factory_publish.PublishContext(
        kind=kind,
        repo_root=tmp_path,
        artifact_dir=artifact,
        issue_number=1,
        base_ref="main",
        branch="factory/issue-1",
        spec_issue=10 if kind == "child" else None,
        epic_branch="factory/epic-10" if kind == "child" else "",
        run_url="https://example.test/run/1",
    )
    pub = factory_publish.Publisher(ctx)
    events: list[object] = []
    pub._prepare_bundle = lambda *a, **k: "deadbeef"  # type: ignore[method-assign]
    pub._publish_single_green = lambda head: events.append(("open_pr", head)) or 0  # type: ignore[method-assign]
    pub._publish_child_green = lambda head: events.append(("integrate", head)) or 0  # type: ignore[method-assign]
    pub._publish_epic_green = lambda: events.append("epic_pr") or 0  # type: ignore[method-assign]
    pub._push_only = lambda head, branch: events.append(("push", head, branch))  # type: ignore[method-assign]
    pub._post_needs_info = lambda number: events.append(("needs_info", number))  # type: ignore[method-assign]
    pub._mark_failure = lambda number, reason, branch: events.append(
        ("failure", number, reason)
    )  # type: ignore[method-assign]
    pub._pause_parent = lambda *a, **k: events.append(("pause_parent",))  # type: ignore[method-assign]
    return pub, events


def test_green_status_opens_pr(tmp_path: Path) -> None:
    pub, events = _publisher(tmp_path, "green")
    assert pub.run() == 0
    assert events == [("open_pr", "deadbeef")]


def test_needs_info_status_posts_questions(tmp_path: Path) -> None:
    pub, events = _publisher(tmp_path, "needs-info")
    assert pub.run() == 0
    assert ("push", "deadbeef", "factory/issue-1") in events
    assert ("needs_info", 1) in events
    assert not any(isinstance(e, tuple) and e[0] == "open_pr" for e in events)


def test_failed_and_wip_statuses_report_failure_without_pr(tmp_path: Path) -> None:
    for status in ("failed", "wip"):
        pub, events = _publisher(tmp_path / status, status)
        assert pub.run() == 1
        assert any(isinstance(e, tuple) and e[0] == "failure" for e in events)
        assert not any(isinstance(e, tuple) and e[0] == "open_pr" for e in events)


def test_green_child_integrates_into_epic(tmp_path: Path) -> None:
    pub, events = _publisher(tmp_path, "green", kind="child")
    assert pub.run() == 0
    assert events == [("integrate", "deadbeef")]


def test_epic_green_opens_pr_and_failed_marks_failure(tmp_path: Path) -> None:
    pub, events = _publisher(tmp_path / "green", "green", kind="epic")
    assert pub.run() == 0
    assert events == ["epic_pr"]

    pub, events = _publisher(tmp_path / "failed", "failed", kind="epic")
    assert pub.run() == 1
    assert any(isinstance(e, tuple) and e[0] == "failure" for e in events)

    pub, events = _publisher(tmp_path / "paused", "paused", kind="epic")
    assert pub.run() == 0
    assert events == []


def test_epic_paused_publish_does_not_label_or_comment_spec(tmp_path: Path) -> None:
    artifact = tmp_path / "artifact"
    artifact.mkdir(parents=True)
    (artifact / "result.json").write_text(
        json.dumps({"status": "paused", "message": "batch in pausa"}),
        encoding="utf-8",
    )
    pub = factory_publish.Publisher(
        factory_publish.PublishContext(
            kind="epic",
            repo_root=tmp_path,
            artifact_dir=artifact,
            issue_number=10,
            base_ref="main",
            branch="factory/epic-10",
            epic_branch="factory/epic-10",
            run_url="https://example.test/run/1",
        )
    )
    gh_calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, **kwargs: object) -> subprocess.CompletedProcess[str]:
        gh_calls.append(args)
        return subprocess.CompletedProcess(["gh", *args], 0, "", "")

    pub._gh = fake_gh  # type: ignore[method-assign]

    assert pub.run() == 0
    assert gh_calls == []


def test_rejected_bundle_never_opens_pr(tmp_path: Path) -> None:
    pub, events = _publisher(tmp_path, "green")

    def reject(*args: object, **kwargs: object) -> str:
        raise factory_publish.PublishError("denylisted path")

    pub._prepare_bundle = reject  # type: ignore[method-assign]
    assert pub.run() == 1
    assert any(
        isinstance(e, tuple) and e[0] == "failure" and "denylisted" in str(e[2])
        for e in events
    )
    assert not any(isinstance(e, tuple) and e[0] == "open_pr" for e in events)
