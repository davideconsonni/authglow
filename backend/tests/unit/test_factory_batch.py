"""Tests for the factory batch (epic/sub-issue) scheduler."""

from __future__ import annotations

from scripts import factory_batch as batch


def _graph(
    nodes: list[tuple[int, str, tuple[int, ...]]],
    *,
    external: dict[int, str] | None = None,
    root: int = 100,
) -> batch.Graph:
    issue_nodes = {
        number: batch.IssueNode(
            number=number,
            title=f"#{number}",
            state=state,
            labels=frozenset(),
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
