"""Dependency DAG algorithms: topological order, cycles, critical path, slack.

This is a from-scratch Critical Path Method (CPM) implementation, on
purpose. The close is a project schedule, not a compute pipeline, and
the quantities that matter to a close manager are the classic CPM ones:
earliest start, latest start, total float (slack), and the critical
path whose length IS the close duration. No graph library is used; the
whole method is about 80 lines and every line is defensible.

Durations are per-task (hours). Edges mean "dependency finishes before
dependent starts". Forward pass computes earliest start/finish; the
backward pass computes latest start/finish against the project's
earliest completion; slack = latest_start - earliest_start; critical
tasks have zero slack (within float tolerance).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

EPS = 1e-9


class CycleError(ValueError):
    def __init__(self, cycle: list[str]):
        self.cycle = cycle
        super().__init__("dependency cycle: " + " -> ".join(cycle + cycle[:1]))


@dataclass
class CpmResult:
    duration: float                      # project length (critical path length)
    earliest_start: dict[str, float]
    earliest_finish: dict[str, float]
    latest_start: dict[str, float]
    latest_finish: dict[str, float]
    slack: dict[str, float]
    critical_path: list[str]             # one critical chain, in order


def topological_order(nodes: list[str], edges: list[tuple[str, str]]) -> list[str]:
    """Kahn's algorithm. Raises CycleError with an actual cycle listed."""
    successors: dict[str, list[str]] = {n: [] for n in nodes}
    indegree: dict[str, int] = {n: 0 for n in nodes}
    for a, b in edges:
        successors[a].append(b)
        indegree[b] += 1

    queue = deque(sorted(n for n in nodes if indegree[n] == 0))
    order: list[str] = []
    while queue:
        n = queue.popleft()
        order.append(n)
        for s in sorted(successors[n]):
            indegree[s] -= 1
            if indegree[s] == 0:
                queue.append(s)

    if len(order) != len(nodes):
        remaining = {n for n in nodes if n not in set(order)}
        cycle = _find_cycle(remaining, successors)
        raise CycleError(cycle)
    return order


def _find_cycle(candidates: set[str], successors: dict[str, list[str]]) -> list[str]:
    start = sorted(candidates)[0]
    path: list[str] = []
    seen: dict[str, int] = {}
    node = start
    while node not in seen:
        seen[node] = len(path)
        path.append(node)
        nxt = [s for s in successors[node] if s in candidates]
        if not nxt:
            return path  # defensive; should not happen for a true cycle
        node = sorted(nxt)[0]
    return path[seen[node]:]


def critical_path(nodes: list[str], edges: list[tuple[str, str]],
                  duration: dict[str, float]) -> CpmResult:
    order = topological_order(nodes, edges)
    predecessors: dict[str, list[str]] = {n: [] for n in nodes}
    successors: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in edges:
        predecessors[b].append(a)
        successors[a].append(b)

    es: dict[str, float] = {}
    ef: dict[str, float] = {}
    for n in order:
        es[n] = max((ef[p] for p in predecessors[n]), default=0.0)
        ef[n] = es[n] + duration[n]
    project = max(ef.values(), default=0.0)

    ls: dict[str, float] = {}
    lf: dict[str, float] = {}
    for n in reversed(order):
        lf[n] = min((ls[s] for s in successors[n]), default=project)
        ls[n] = lf[n] - duration[n]

    slack = {n: ls[n] - es[n] for n in nodes}

    # Walk one critical chain: start at a zero-slack source, follow
    # zero-slack successors whose earliest start equals our earliest finish.
    path: list[str] = []
    current = None
    for n in order:
        if slack[n] <= EPS and not predecessors[n] and ef[n] > 0:
            current = n
            break
    while current is not None:
        path.append(current)
        nxt = None
        for s in sorted(successors[current]):
            if slack[s] <= EPS and abs(es[s] - ef[current]) <= EPS:
                nxt = s
                break
        current = nxt

    return CpmResult(
        duration=project,
        earliest_start=es, earliest_finish=ef,
        latest_start=ls, latest_finish=lf,
        slack=slack, critical_path=path,
    )
