"""Pure batch planning: dependency graph, next action and plan rendering."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set

INTEGRATED_RE = re.compile(r"(?im)^Factory-Issue:\s*#(\d+)\s*$")
PAUSE_LABELS = ("needs-info", "factory-failed")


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
