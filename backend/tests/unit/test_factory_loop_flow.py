"""Behaviour tests for the factory repair loop (no git/opencode/CI needed)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.factory import loop as factory_loop


def _loop(tmp_path: Path, max_repairs: int = 2) -> factory_loop.FactoryLoop:
    loop = factory_loop.FactoryLoop(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        issue_number="139",
        base_ref="main",
        max_repairs=max_repairs,
    )
    loop.attempts_dir.mkdir(parents=True, exist_ok=True)
    return loop


def _failure(loop: factory_loop.FactoryLoop, phase: str = "full") -> factory_loop.GateOutcome:
    digest = loop.factory_dir / "verify-failure.md"
    digest.write_text("# Verification failure\n\nboom\n", encoding="utf-8")
    summary = loop.attempts_dir / "failure-summary.md"
    summary.write_text("- Backend tests: failed\n", encoding="utf-8")
    failed_nodes = loop.attempts_dir / "failed-nodes.txt"
    failed_nodes.write_text("tests/unit/test_rbac.py::test_x\n", encoding="utf-8")
    return factory_loop.GateOutcome(False, digest, failed_nodes, summary, phase)


def _ok(loop: factory_loop.FactoryLoop) -> factory_loop.GateOutcome:
    summary = loop.attempts_dir / "ok-summary.md"
    summary.write_text("- Backend tests: passed\n", encoding="utf-8")
    return factory_loop.GateOutcome(
        True,
        loop.factory_dir / "verify-failure.md",
        loop.attempts_dir / "failed-nodes.txt",
        summary,
        "passed",
    )


def _agent_ok(summary: str = "fixed") -> factory_loop.AgentResult:
    return factory_loop.AgentResult(True, "ses_1", summary, [], False)


def test_repair_loop_succeeds_after_one_repair(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    (loop.factory_dir / "setup-seconds.txt").write_text("12\n", encoding="utf-8")
    loop.history = []
    loop.attempt_no = 1
    calls: list[str] = []
    outcomes = iter([_ok(loop)])

    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        calls.append(kind) or _agent_ok()
    )
    loop._head = lambda: "abc"  # type: ignore[method-assign]
    loop._is_dirty = lambda: True  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: None  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._push_branch = lambda: None  # type: ignore[method-assign]
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]
    loop._evaluate_gates = lambda attempt_no, **kwargs: next(outcomes)  # type: ignore[method-assign]

    code = loop._repair_loop(_failure(loop), "implement")
    assert code == 0
    assert calls == ["repair"]
    verification = loop.verification_file.read_text(encoding="utf-8")
    assert "Attempt 1 (implement): failed at full gate" in verification
    assert "Attempt 2 (repair): passed" in verification
    result = json.loads(loop.result_file.read_text(encoding="utf-8"))
    assert result["status"] == "green"
    assert result["setup_seconds"] == 12.0
    assert result["repairs"] == 1
    assert result["attempts"] == 2
    assert result["tokens"] is None
    assert result["cost_usd"] is None
    assert "agent_seconds" in result
    assert "gate_seconds" in result


def test_repair_loop_stops_when_no_progress(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    loop.history = []
    loop.attempt_no = 1
    calls: list[str] = []

    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        calls.append(kind) or _agent_ok()
    )
    loop._head = lambda: "abc"  # type: ignore[method-assign]
    loop._is_dirty = lambda: False  # type: ignore[method-assign]
    loop._push_branch = lambda: None  # type: ignore[method-assign]
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]

    code = loop._repair_loop(_failure(loop), "implement")
    assert code == 1
    assert calls == ["repair"]
    assert "no changes" in loop.failure_summary_file.read_text(encoding="utf-8")


def test_repair_loop_honours_max_repairs(tmp_path: Path) -> None:
    loop = _loop(tmp_path, max_repairs=2)
    loop.history = []
    loop.attempt_no = 1
    calls: list[str] = []

    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        calls.append(kind) or _agent_ok()
    )
    loop._head = lambda: "abc"  # type: ignore[method-assign]
    loop._is_dirty = lambda: True  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: None  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._push_branch = lambda: None  # type: ignore[method-assign]
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]
    loop._evaluate_gates = lambda attempt_no, **kwargs: _failure(loop)  # type: ignore[method-assign]

    code = loop._repair_loop(_failure(loop), "implement")
    assert code == 1
    assert calls == ["repair", "repair"]
    assert "after 2 repair round(s)" in loop.failure_summary_file.read_text(encoding="utf-8")


def test_initial_attempt_skips_delta_gate(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    captured: dict[str, object] = {}
    loop._head = lambda: "abc"  # type: ignore[method-assign]
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: _agent_ok()  # type: ignore[method-assign]
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: None  # type: ignore[method-assign]
    loop._merge_in_progress = lambda: False  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._push_branch = lambda: None  # type: ignore[method-assign]

    def evaluate(attempt_no: int, **kwargs: object) -> factory_loop.GateOutcome:
        captured.update(kwargs)
        return _ok(loop)

    loop._evaluate_gates = evaluate  # type: ignore[method-assign]
    _code, outcome = loop._run_initial_agent("implement")
    assert outcome is not None and outcome.ok
    assert captured["delta_from"] is None


def test_resume_with_green_gate_opens_without_agent_call(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    loop.history = []
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._merge_main = lambda: "clean"  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._evaluate_gates = lambda attempt_no, **kwargs: _ok(loop)  # type: ignore[method-assign]

    def fail_if_called(*args: object, **kwargs: object) -> None:
        raise AssertionError("agent must not be invoked when the resumed branch is green")

    loop._invoke_agent = fail_if_called  # type: ignore[method-assign]
    code = loop.run()
    assert code == 0
    assert loop.verification_file.exists()
    assert "resume" in loop.verification_file.read_text(encoding="utf-8")


def test_repair_loop_handles_acceptance_only_change(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    loop.history = []
    loop.attempt_no = 1
    loop.acceptance_file.write_text("- [ ] Criterion one\n", encoding="utf-8")
    calls: list[str] = []
    outcomes = iter([_ok(loop)])

    def agent(
        kind: str, attempt_no: int, digest_path: Path | None = None
    ) -> factory_loop.AgentResult:
        calls.append(kind)
        loop.acceptance_file.write_text("- [x] Criterion one\n", encoding="utf-8")
        return _agent_ok()

    loop._invoke_agent = agent  # type: ignore[method-assign]
    loop._head = lambda: "abc"  # type: ignore[method-assign]
    loop._is_dirty = lambda: False  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: None  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._push_branch = lambda: None  # type: ignore[method-assign]
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]
    loop._evaluate_gates = lambda attempt_no, **kwargs: next(outcomes)  # type: ignore[method-assign]

    code = loop._repair_loop(_failure(loop, "result"), "implement")
    assert code == 0
    assert calls == ["repair"]


def test_push_after_sync_merges_latest_base_before_pushing(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    events: list[tuple[str, ...]] = []

    def fake_git(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        events.append(args)
        returncode = 1 if args[0] == "merge-base" else 0
        return subprocess.CompletedProcess(list(args), returncode, "", "")

    loop._git = fake_git  # type: ignore[method-assign]
    loop._merge_in_progress = lambda: False  # type: ignore[method-assign]
    loop._push_branch = lambda: events.append(("push",))  # type: ignore[method-assign]

    loop._push_after_sync()

    assert ("fetch", "origin", loop.base_ref) in events
    assert ("merge", "--no-edit", f"origin/{loop.base_ref}") in events
    assert events[-1] == ("push",)


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )

    git("init", "-q")
    git("config", "user.email", "factory@example.test")
    git("config", "user.name", "Factory Test")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def _repo_loop(tmp_path: Path, repo: Path) -> factory_loop.FactoryLoop:
    loop = factory_loop.FactoryLoop(
        repo_root=repo,
        factory_dir=tmp_path / "factory",
        issue_number="139",
        base_ref="main",
        max_repairs=2,
    )
    loop.attempts_dir.mkdir(parents=True, exist_ok=True)
    return loop


def _git_output(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def test_agent_failure_saves_wip_commit_and_pushes(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)
    loop = _repo_loop(tmp_path, repo)
    pushed: list[bool] = []

    def failing_agent(kind: str, attempt_no: int, digest_path: Path | None = None):
        (repo / "partial.py").write_text("partial work\n", encoding="utf-8")
        return factory_loop.AgentResult(False, None, "", ["timed out"], True)

    loop._invoke_agent = failing_agent  # type: ignore[method-assign]
    loop._push_branch = lambda: pushed.append(True)  # type: ignore[method-assign]

    code, outcome = loop._run_initial_agent("implement")

    assert code == 1
    assert outcome is None
    assert pushed == [True]
    message = _git_output(repo, "log", "-1", "--format=%B")
    assert "Factory-State: wip" in message
    files = _git_output(repo, "show", "--name-only", "--format=", "HEAD")
    assert "partial.py" in files
    assert "Agent run failed" in loop.failure_summary_file.read_text(encoding="utf-8")
    result = json.loads(loop.result_file.read_text(encoding="utf-8"))
    assert result["status"] == "wip"


def test_agent_failure_without_changes_does_not_commit_or_push(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)
    loop = _repo_loop(tmp_path, repo)
    before = _git_output(repo, "rev-parse", "HEAD")
    pushed: list[bool] = []

    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        factory_loop.AgentResult(False, None, "", ["boom"], False)
    )
    loop._push_branch = lambda: pushed.append(True)  # type: ignore[method-assign]

    code, _ = loop._run_initial_agent("implement")

    assert code == 1
    assert pushed == []
    assert _git_output(repo, "rev-parse", "HEAD") == before
    result = json.loads(loop.result_file.read_text(encoding="utf-8"))
    assert result["status"] == "failed"


def test_save_wip_aborts_merge_in_progress_before_committing(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    calls: list[tuple[str, ...]] = []
    pushed: list[bool] = []

    def fake_git(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(list(args), 0, "", "")

    loop._merge_in_progress = lambda: True  # type: ignore[method-assign]
    loop._git = fake_git  # type: ignore[method-assign]
    loop._head = lambda: "new"  # type: ignore[method-assign]
    loop._is_dirty = lambda: False  # type: ignore[method-assign]
    loop._protected_changes = lambda: []  # type: ignore[method-assign]
    loop._push_branch = lambda: pushed.append(True)  # type: ignore[method-assign]

    loop._save_wip("old")

    assert calls[0] == ("merge", "--abort")
    assert any("--allow-empty" in args for args in calls)
    assert pushed == [True]


def test_wip_touching_protected_path_is_not_pushed(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)
    loop = _repo_loop(tmp_path, repo)
    pushed: list[bool] = []

    def failing_agent(kind: str, attempt_no: int, digest_path: Path | None = None):
        target = repo / "backend" / "scripts" / "verify.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# tampered\n", encoding="utf-8")
        return factory_loop.AgentResult(False, None, "", ["exit 137"], False)

    loop._invoke_agent = failing_agent  # type: ignore[method-assign]
    loop._push_branch = lambda: pushed.append(True)  # type: ignore[method-assign]

    code, _ = loop._run_initial_agent("implement")

    assert code == 1
    assert pushed == []
    summary = loop.failure_summary_file.read_text(encoding="utf-8")
    assert "Agent run failed" in summary


def test_wip_save_error_does_not_hide_original_failure(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    loop._head = lambda: "abc"  # type: ignore[method-assign]
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        factory_loop.AgentResult(False, None, "", ["original failure"], False)
    )

    def broken_save(prev_head: str) -> None:
        raise RuntimeError("disk full")

    loop._save_wip = broken_save  # type: ignore[method-assign]

    code, _ = loop._run_initial_agent("implement")

    assert code == 1
    assert "Agent run failed" in loop.failure_summary_file.read_text(encoding="utf-8")
    assert "original failure" in loop.failure_summary_file.read_text(encoding="utf-8")


def test_repair_failure_saves_wip_commit_and_pushes(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)
    loop = _repo_loop(tmp_path, repo)
    pushed: list[bool] = []

    def failing_agent(kind: str, attempt_no: int, digest_path: Path | None = None):
        (repo / "repair.py").write_text("partial repair\n", encoding="utf-8")
        return factory_loop.AgentResult(False, None, "", ["timeout"], True)

    loop._invoke_agent = failing_agent  # type: ignore[method-assign]
    loop._push_branch = lambda: pushed.append(True)  # type: ignore[method-assign]

    code = loop._repair_loop(_failure(loop), "implement")

    assert code == 1
    assert pushed == [True]
    message = _git_output(repo, "log", "-1", "--format=%B")
    assert "Factory-State: wip" in message
    files = _git_output(repo, "show", "--name-only", "--format=", "HEAD")
    assert "repair.py" in files


def test_resume_with_wip_commit_calls_continue_agent(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)
    (repo / "work.py").write_text("unfinished\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "chore(factory): wip", "-m", "Factory-State: wip"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    loop = _repo_loop(tmp_path, repo)
    calls: list[str] = []
    loop.history = []
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._merge_main = lambda: "clean"  # type: ignore[method-assign]
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        calls.append(kind) or _agent_ok()
    )
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: None  # type: ignore[method-assign]
    loop._merge_in_progress = lambda: False  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._push_after_sync = lambda: None  # type: ignore[method-assign]
    loop._evaluate_gates = lambda attempt_no, **kwargs: _ok(loop)  # type: ignore[method-assign]

    code = loop.run()

    assert code == 0
    assert calls == ["continue"]
    prompt = loop._prompt_for("continue", None)
    assert "interrupted" in prompt


def test_wip_branch_with_conflict_runs_continue_agent_before_success(
    tmp_path: Path,
) -> None:
    repo = _git_repo(tmp_path)
    (repo / "work.py").write_text("unfinished\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "chore(factory): wip", "-m", "Factory-State: wip"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    loop = _repo_loop(tmp_path, repo)
    calls: list[str] = []
    loop.history = []
    loop._assert_protected_untouched = lambda: None  # type: ignore[method-assign]
    loop._merge_main = lambda: "conflict"  # type: ignore[method-assign]
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        calls.append(kind) or _agent_ok()
    )
    loop._has_conflict_leftovers = lambda: False  # type: ignore[method-assign]
    loop._needs_info_present = lambda: False  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: None  # type: ignore[method-assign]
    loop._merge_in_progress = lambda: False  # type: ignore[method-assign]
    loop._commits_ahead = lambda: 1  # type: ignore[method-assign]
    loop._push_after_sync = lambda: None  # type: ignore[method-assign]
    loop._evaluate_gates = lambda attempt_no, **kwargs: _ok(loop)  # type: ignore[method-assign]

    code = loop.run()

    assert code == 0
    assert calls == ["conflict", "continue"]
    result = json.loads(loop.result_file.read_text(encoding="utf-8"))
    assert result["status"] == "green"


def test_resolve_in_progress_conflict_commits_and_leaves_push_to_caller(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    calls: list[tuple[str, ...]] = []
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: (  # type: ignore[method-assign]
        calls.append(("agent", kind)) or _agent_ok()
    )
    loop._has_conflict_leftovers = lambda: False  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: calls.append(("commit", message))  # type: ignore[method-assign]
    loop._merge_in_progress = lambda: False  # type: ignore[method-assign]
    loop._assert_protected_untouched = lambda: calls.append(("protected",))  # type: ignore[method-assign]
    loop._abort_merge = lambda: calls.append(("abort",))  # type: ignore[method-assign]

    loop.resolve_in_progress_conflict()

    assert calls[0] == ("agent", "conflict")
    assert calls[1][0] == "commit"
    assert "resolve conflicts for issue #139" in calls[1][1]
    assert ("protected",) in calls
    assert ("abort",) not in calls


def test_resolve_in_progress_conflict_aborts_on_leftover_markers(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    calls: list[tuple[str, ...]] = []
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: _agent_ok()  # type: ignore[method-assign]
    loop._has_conflict_leftovers = lambda: True  # type: ignore[method-assign]
    loop._commit_remaining = lambda message: calls.append(("commit", message))  # type: ignore[method-assign]
    loop._abort_merge = lambda: calls.append(("abort",))  # type: ignore[method-assign]

    with pytest.raises(factory_loop.LoopError, match="Conflict markers remained"):
        loop.resolve_in_progress_conflict()

    assert ("abort",) in calls
    assert not any(entry[0] == "commit" for entry in calls)


def test_resolve_in_progress_conflict_aborts_when_agent_fails(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    calls: list[tuple[str, ...]] = []
    loop._invoke_agent = lambda kind, attempt_no, digest_path=None: factory_loop.AgentResult(  # type: ignore[method-assign]
        False, None, "", ["boom"], False
    )
    loop._commit_remaining = lambda message: calls.append(("commit", message))  # type: ignore[method-assign]
    loop._abort_merge = lambda: calls.append(("abort",))  # type: ignore[method-assign]

    with pytest.raises(factory_loop.LoopError, match="Agent run failed"):
        loop.resolve_in_progress_conflict()

    assert ("abort",) in calls
    assert not any(entry[0] == "commit" for entry in calls)
