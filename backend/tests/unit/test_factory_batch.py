"""Tests for the factory batch (epic/sub-issue) scheduler."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import ClassVar

import pytest

from scripts.factory import batch
from scripts.factory import loop as factory_loop


def test_build_batch_plan_lists_states_blockers_and_order() -> None:
    graph = _graph(
        [(148, "open", ()), (149, "open", ()), (150, "open", (148, 149))],
        root=138,
    )
    plan = batch.build_batch_plan(graph, set())
    assert "Factory batch plan — epic #138" in plan
    assert "| #148 | #148 | ready | — | 1 |" in plan
    assert "| #149 | #149 | ready | — | 2 |" in plan
    assert "| #150 | #150 | waiting | #148 (open), #149 (open) | 3 |" in plan
    assert "Planned order: #148 → #149 → #150" in plan


def test_build_batch_plan_marks_closed_integrated_and_external_wait() -> None:
    graph = _graph(
        [(139, "closed", ()), (140, "open", ()), (141, "open", (140, 500))],
        external={500: "open"},
        root=138,
    )
    plan = batch.build_batch_plan(graph, integrated={140})
    assert "| #139 | #139 | closed | — | — |" in plan
    assert "| #140 | #140 | integrated | — | — |" in plan
    assert "| #141 | #141 | waiting | #140 (integrated), #500 (external, open) | — |" in plan
    assert "Planned order: — (nothing runnable)" in plan
    assert "Waiting on external open blockers: #500" in plan


def test_build_batch_plan_marks_paused_child_for_resume() -> None:
    graph = _graph([(148, "open", ())], root=138)
    plan = batch.build_batch_plan(graph, set(), resumable={148})
    assert "| #148 | #148 | resume | — | 1 |" in plan
    assert "Planned order: #148" in plan


def test_build_batch_plan_reports_cycle() -> None:
    graph = _graph([(1, "open", (2,)), (2, "open", (1,))], root=138)
    plan = batch.build_batch_plan(graph, set())
    assert "Dependency cycle: #1, #2" in plan


def _graph(
    nodes: list[tuple[int, str, tuple[int, ...]]],
    *,
    external: dict[int, str] | None = None,
    root: int = 100,
    labels: dict[int, frozenset[str]] | None = None,
) -> batch.Graph:
    node_labels = labels or {}
    issue_nodes = {
        number: batch.IssueNode(
            number=number,
            title=f"#{number}",
            state=state,
            labels=node_labels.get(number, frozenset()),
            blockers=blockers,
        )
        for number, state, blockers in nodes
    }
    return batch.Graph(
        root=root,
        nodes=issue_nodes,
        order=tuple(number for number, _state, _blockers in nodes),
        external_states=external or {},
    )


def test_parse_integrated_reads_commit_trailers() -> None:
    text = (
        "chore(factory): integrate issue #139 into epic #138\n\n"
        "Factory-Issue: #139\n"
        "\n\n"
        "chore(factory): integrate issue #140 into epic #138\n"
        "Factory-Issue: #140\n"
    )
    assert batch.parse_integrated(text) == {139, 140}


def test_plan_next_done_when_all_closed_or_integrated() -> None:
    graph = _graph([(139, "closed", ()), (140, "open", (139,))])
    assert batch.plan_next(graph, integrated=set()).kind == "start"
    assert batch.plan_next(graph, integrated={140}).kind == "done"
    assert batch.plan_next(_graph([(139, "closed", ()), (140, "closed", ())]), set()).kind == "done"


def test_plan_next_respects_internal_blockers_sequentially() -> None:
    graph = _graph(
        [
            (139, "open", ()),
            (140, "open", (139,)),
            (141, "open", ()),
        ]
    )
    # One child at a time; ready nodes follow the sub-issue order, so #140
    # becomes eligible before independent sibling #141.
    assert batch.plan_next(graph, set()) == batch.Action("start", issue=139)
    assert batch.plan_next(graph, {139}) == batch.Action("start", issue=140)
    assert batch.plan_next(graph, {139, 140}) == batch.Action("start", issue=141)
    assert batch.plan_next(graph, {139, 140, 141}).kind == "done"


def test_plan_next_diamond_order() -> None:
    graph = _graph(
        [
            (1, "open", ()),
            (2, "open", (1,)),
            (3, "open", (1,)),
            (4, "open", (2, 3)),
        ]
    )
    assert batch.plan_next(graph, set()).issue == 1
    assert batch.plan_next(graph, {1}).issue == 2
    assert batch.plan_next(graph, {1, 2}).issue == 3
    assert batch.plan_next(graph, {1, 2, 3}).issue == 4


def test_plan_next_resumes_paused_child_before_starting_new_one() -> None:
    graph = _graph([(139, "open", ()), (140, "open", ())])
    action = batch.plan_next(graph, set(), resumable={140}, resume_needs_info={140})
    assert action.kind == "resume"
    assert action.issue == 140
    assert action.resume_needs_info is True


def test_plan_next_waits_for_external_open_blocker() -> None:
    graph = _graph([(139, "open", (500,))], external={500: "open"})
    action = batch.plan_next(graph, set())
    assert action == batch.Action("wait", waiting_blockers=(500,))


def test_plan_next_unblocks_when_external_blocker_closed() -> None:
    graph = _graph([(139, "open", (500,))], external={500: "closed"})
    assert batch.plan_next(graph, set()) == batch.Action("start", issue=139)


def test_plan_next_detects_cycle() -> None:
    graph = _graph([(1, "open", (2,)), (2, "open", (1,))])
    action = batch.plan_next(graph, set())
    assert action.kind == "cycle"
    assert action.cycle_nodes == (1, 2)


def test_plan_next_ignores_blockers_already_integrated() -> None:
    graph = _graph([(139, "open", ()), (140, "open", (139,))])
    assert batch.plan_next(graph, {139}).issue == 140


def test_prepare_issue_context_filters_untrusted_comments(tmp_path: Path) -> None:
    payload = {
        "number": 139,
        "title": "Issue title",
        "body": "Issue body",
        "labels": [],
        "comments": [
            {
                "body": "UNTRUSTED_INJECTION",
                "author": {"login": "mallory"},
                "authorAssociation": "NONE",
            },
            {
                "body": "TRUSTED_ANSWER",
                "author": {"login": "davideconsonni"},
                "authorAssociation": "OWNER",
            },
            {
                "body": "FACTORY_BOT_QUESTION",
                "author": {"login": "github-actions"},
                "authorAssociation": "NONE",
            },
        ],
    }

    class _Gh:
        def issue_view_json(self, number: int) -> dict[str, object]:
            assert number == 139
            return payload

    batch.prepare_issue_context(139, tmp_path, _Gh())  # type: ignore[arg-type]

    issue_md = (tmp_path / "issue.md").read_text(encoding="utf-8")
    issue_spec = (tmp_path / "issue-spec.md").read_text(encoding="utf-8")
    assert "UNTRUSTED_INJECTION" not in issue_md
    assert "UNTRUSTED_INJECTION" not in issue_spec
    assert "TRUSTED_ANSWER" in issue_md
    assert "TRUSTED_ANSWER" in issue_spec
    assert "FACTORY_BOT_QUESTION" in issue_md
    assert "FACTORY_BOT_QUESTION" not in issue_spec


class _FakeGh:
    def __init__(self, root_labels: list[str] | None = None) -> None:
        self.comments: list[tuple[int, str]] = []
        self.label_edits: list[tuple[int, dict[str, list[str]]]] = []
        self.root_labels = list(root_labels or [])

    def comment(self, number: int, body: str) -> None:
        self.comments.append((number, body))

    def issue(self, number: int) -> dict[str, object]:
        return {"labels": [{"name": name} for name in self.root_labels]}

    def edit_labels(
        self,
        number: int,
        *,
        remove: list[str] | None = None,
        add: list[str] | None = None,
    ) -> None:
        self.label_edits.append((number, {"remove": list(remove or []), "add": list(add or [])}))


class _FakeLoop:
    instances: ClassVar[list["_FakeLoop"]] = []

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.ran = False
        _FakeLoop.instances.append(self)

    def run(self) -> int:
        self.ran = True
        return 0


def test_batch_runner_run_integrates_child_and_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: run() populates self.graph; _run_child/_finish_batch must use it."""
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    summary_path = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    _FakeLoop.instances = []

    graph = _graph([(147, "open", ())], root=100)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    monkeypatch.setattr(batch, "prepare_issue_context", lambda number, target, gh: None)
    monkeypatch.setattr(factory_loop, "FactoryLoop", _FakeLoop)

    runner = batch.BatchRunner(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        spec_issue=100,
    )
    runner.gh = _FakeGh()  # type: ignore[assignment]
    git_calls: list[tuple[str, ...]] = []

    def fake_git(*args: str) -> subprocess.CompletedProcess[str]:
        git_calls.append(args)
        stdout = "1\n" if args[:2] == ("rev-list", "--count") else ""
        return subprocess.CompletedProcess(["git", *args], 0, stdout, "")

    runner._git = fake_git  # type: ignore[method-assign]
    runner._merge_origin_main = lambda: None  # type: ignore[method-assign]
    runner._ensure_epic_published = lambda: None  # type: ignore[method-assign]
    runner._integrated_from_epic = lambda: set()  # type: ignore[method-assign]
    runner._run_final_gate = lambda: (True, "- All checks passed")  # type: ignore[method-assign]

    code = runner.run()

    assert code == 0
    assert runner.integrated == {147}
    assert len(_FakeLoop.instances) == 1
    loop = _FakeLoop.instances[0]
    assert loop.ran
    assert loop.kwargs["base_ref"] == "factory/epic-100"
    assert loop.kwargs["branch"] == "factory/epic-100-issue-147"
    closes = (tmp_path / "factory" / "closes-lines.txt").read_text(encoding="utf-8").splitlines()
    assert closes == ["Closes #100", "Closes #147"]
    assert ("push", "origin", "HEAD:refs/heads/factory/epic-100") in git_calls
    assert (
        "merge",
        "--no-ff",
        "-m",
        "chore(factory): integrate issue #147 into epic #100",
        "-m",
        "Factory-Issue: #147",
        "factory/epic-100-issue-147",
    ) in git_calls
    comments = runner.gh.comments  # type: ignore[attr-defined]
    assert any(number == 147 and "integrata nel branch" in body for number, body in comments)
    assert any(number == 100 and "Factory batch plan" in body for number, body in comments)
    summary = summary_path.read_text(encoding="utf-8")
    assert "Factory batch plan — epic #100" in summary
    assert "Planned order: #147" in summary


def _stub_git_output(runner: batch.BatchRunner, rev_list: str = "") -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    def fake_git(*args: str) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        stdout = rev_list if args[:2] == ("rev-list", "--count") else ""
        return subprocess.CompletedProcess(["git", *args], 0, stdout, "")

    runner._git = fake_git  # type: ignore[method-assign]
    return calls


def test_batch_plan_mode_emits_tickets_for_the_matrix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    graph = _graph(
        [(148, "open", ()), (149, "open", ()), (150, "open", (148, 149))],
        root=138,
    )
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    _stub_git_output(runner)

    assert runner.plan() == 0

    text = output.read_text(encoding="utf-8")
    assert 'tickets=["148", "149", "150"]' in text
    assert "blocked=false" in text
    assert any(
        "Factory batch plan" in body
        for _number, body in runner.gh.comments  # type: ignore[attr-defined]
    )


def test_batch_plan_mode_pauses_on_external_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    graph = _graph([(148, "open", (500,))], external={500: "open"}, root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    _stub_git_output(runner)

    assert runner.plan() == 0

    text = output.read_text(encoding="utf-8")
    assert "tickets=[]" in text
    assert "blocked=true" in text
    assert any(
        "in attesa dei blocker" in body
        for _number, body in runner.gh.comments  # type: ignore[attr-defined]
    )


def test_decide_child_only_runs_the_next_planned_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    graph = _graph([(148, "open", ()), (149, "open", ())], root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    _stub_git_output(runner)

    assert runner.decide_child(148) == 0
    assert "run=true" in output.read_text(encoding="utf-8")

    output.unlink()
    assert runner.decide_child(149) == 0
    assert "run=false" in output.read_text(encoding="utf-8")


def test_run_child_skips_when_not_the_next_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    _FakeLoop.instances = []
    graph = _graph([(148, "open", ()), (149, "open", ())], root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    monkeypatch.setattr(factory_loop, "FactoryLoop", _FakeLoop)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    runner._merge_origin_main = lambda: None  # type: ignore[method-assign]
    _stub_git_output(runner)

    assert runner.run_child(149) == 0

    assert "blocked=false" in output.read_text(encoding="utf-8")
    assert _FakeLoop.instances == []


def test_run_child_integrates_selected_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    _FakeLoop.instances = []
    graph = _graph([(147, "open", ())], root=100)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    monkeypatch.setattr(batch, "prepare_issue_context", lambda number, target, gh: None)
    monkeypatch.setattr(factory_loop, "FactoryLoop", _FakeLoop)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=100)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    runner._merge_origin_main = lambda: None  # type: ignore[method-assign]
    calls = _stub_git_output(runner)

    assert runner.run_child(147) == 0

    assert runner.integrated == {147}
    assert len(_FakeLoop.instances) == 1
    assert _FakeLoop.instances[0].kwargs["branch"] == "factory/epic-100-issue-147"
    assert ("push", "origin", "HEAD:refs/heads/factory/epic-100") in calls


def test_run_child_does_not_integrate_wip_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    _FakeLoop.instances = []
    monkeypatch.setattr(batch, "prepare_issue_context", lambda number, target, gh: None)
    monkeypatch.setattr(factory_loop, "FactoryLoop", _FakeLoop)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=100)
    runner.graph = _graph([(147, "open", ())], root=100)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    calls = _stub_git_output(runner)
    runner._child_is_wip = lambda branch: True  # type: ignore[method-assign]

    outcome = runner._run_child(147, resume_needs_info=False)

    assert outcome == "failed"
    assert runner.integrated == set()
    assert not any(args[0] == "merge" for args in calls)
    assert ("push", "origin", "HEAD:refs/heads/factory/epic-100") not in calls
    assert any(
        number == 147 and edit["add"] == ["factory-failed"]
        for number, edit in runner.gh.label_edits  # type: ignore[attr-defined]
    )


def test_batch_finish_pauses_when_plan_is_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    graph = _graph([(148, "open", ())], root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh(root_labels=["factory"])  # type: ignore[assignment]
    runner._merge_origin_main = lambda: None  # type: ignore[method-assign]
    _stub_git_output(runner)

    assert runner.finish() == 0

    assert "blocked=true" in output.read_text(encoding="utf-8")
    assert any(
        "piano non e' completo" in body
        for _number, body in runner.gh.comments  # type: ignore[attr-defined]
    )


def test_batch_finish_does_not_repeat_pause_when_parent_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    graph = _graph([(148, "open", ())], root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh(root_labels=[])  # type: ignore[assignment]
    runner._merge_origin_main = lambda: None  # type: ignore[method-assign]
    _stub_git_output(runner)

    assert runner.finish() == 0

    assert "blocked=true" in output.read_text(encoding="utf-8")
    assert runner.gh.comments == []  # type: ignore[attr-defined]


def test_batch_finish_runs_final_gate_when_plan_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "gh-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    graph = _graph([(147, "closed", ())], root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    monkeypatch.setattr(batch, "prepare_issue_context", lambda number, target, gh: None)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    runner._merge_origin_main = lambda: None  # type: ignore[method-assign]
    runner._run_final_gate = lambda: (True, "- All checks passed")  # type: ignore[method-assign]
    _stub_git_output(runner, rev_list="1\n")

    assert runner.finish() == 0

    assert "blocked=false" in output.read_text(encoding="utf-8")
    closes = (tmp_path / "factory" / "closes-lines.txt").read_text(encoding="utf-8").splitlines()
    assert closes == ["Closes #138", "Closes #147"]
    assert (tmp_path / "factory" / "verification.md").exists()


def test_finish_gate_writes_result_without_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = _graph([(147, "closed", ())], root=138)
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    _stub_git_output(runner)
    runner._run_final_gate = lambda: (True, "- All checks passed")  # type: ignore[method-assign]

    assert runner.finish_gate() == 0

    result = json.loads((tmp_path / "factory" / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "green"
    assert (tmp_path / "factory" / "verification.md").exists()
    assert runner.gh.comments == []  # type: ignore[attr-defined]
    assert runner.gh.label_edits == []  # type: ignore[attr-defined]


def test_finish_gate_marks_incomplete_batch_paused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = _graph(
        [(148, "open", ())],
        root=138,
        labels={148: frozenset({"needs-info"})},
    )
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    runner = batch.BatchRunner(
        repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138
    )
    runner.gh = _FakeGh()  # type: ignore[assignment]
    _stub_git_output(runner)

    assert runner.finish_gate() == 0

    result = json.loads((tmp_path / "factory" / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "paused"
    assert not (tmp_path / "factory" / "failure-summary.md").exists()
    assert runner.gh.comments == []  # type: ignore[attr-defined]
    assert runner.gh.label_edits == []  # type: ignore[attr-defined]


def test_needs_info_child_pause_does_not_mark_spec_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.factory import publish as factory_publish

    graph = _graph(
        [(148, "open", ())],
        root=138,
        labels={148: frozenset({"needs-info"})},
    )
    monkeypatch.setattr(batch, "fetch_graph", lambda root, gh: graph)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    runner = batch.BatchRunner(
        repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138
    )
    runner.gh = _FakeGh()  # type: ignore[assignment]
    _stub_git_output(runner)
    assert runner.finish_gate() == 0

    pub = factory_publish.Publisher(
        factory_publish.PublishContext(
            kind="epic",
            repo_root=tmp_path,
            artifact_dir=tmp_path / "factory",
            issue_number=138,
            base_ref="main",
            branch="factory/epic-138",
            epic_branch="factory/epic-138",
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


def _conflict_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[batch.BatchRunner, list[tuple[str, ...]]]:
    monkeypatch.setattr(batch, "prepare_issue_context", lambda number, target, gh: None)
    runner = batch.BatchRunner(repo_root=tmp_path, factory_dir=tmp_path / "factory", spec_issue=138)
    runner.gh = _FakeGh()  # type: ignore[assignment]
    calls: list[tuple[str, ...]] = []

    def fake_git(*args: str) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        failing = args[0] == "merge-base" or args[:2] == ("merge", "--no-edit")
        returncode = 1 if failing else 0
        return subprocess.CompletedProcess(["git", *args], returncode, "", "")

    runner._git = fake_git  # type: ignore[method-assign]
    return runner, calls


def test_merge_origin_main_resolves_conflict_with_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loops: list[object] = []

    class _ConflictLoop:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            self.resolved = False
            loops.append(self)

        def resolve_in_progress_conflict(self) -> None:
            self.resolved = True

    monkeypatch.setattr(factory_loop, "FactoryLoop", _ConflictLoop)
    runner, calls = _conflict_runner(tmp_path, monkeypatch)

    runner._merge_origin_main()

    assert len(loops) == 1
    loop = loops[0]
    assert loop.resolved  # type: ignore[attr-defined]
    assert loop.kwargs["issue_number"] == "138"  # type: ignore[attr-defined]
    assert loop.kwargs["branch"] == "factory/epic-138"  # type: ignore[attr-defined]
    assert ("merge", "--abort") not in calls
    assert ("push", "origin", "HEAD:refs/heads/factory/epic-138") in calls


def test_merge_origin_main_aborts_when_agent_cannot_resolve_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FailingLoop:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

        def resolve_in_progress_conflict(self) -> None:
            raise factory_loop.LoopError("agent could not resolve")

    monkeypatch.setattr(factory_loop, "FactoryLoop", _FailingLoop)
    runner, calls = _conflict_runner(tmp_path, monkeypatch)

    with pytest.raises(batch.BatchError, match="automatic resolution failed"):
        runner._merge_origin_main()

    assert ("merge", "--abort") in calls
    assert ("push", "origin", "HEAD:refs/heads/factory/epic-138") not in calls
