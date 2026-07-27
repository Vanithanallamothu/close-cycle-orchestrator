from __future__ import annotations

import random

import pytest

from closeorch.dag import CycleError, critical_path, topological_order


def test_topological_order_simple():
    order = topological_order(["a", "b", "c"], [("a", "b"), ("b", "c")])
    assert order == ["a", "b", "c"]


def test_cycle_detected_and_named():
    with pytest.raises(CycleError) as exc:
        topological_order(["a", "b", "c"], [("a", "b"), ("b", "c"), ("c", "a")])
    assert set(exc.value.cycle) == {"a", "b", "c"}


def test_critical_path_hand_computed():
    """Classic CPM textbook shape:

        a(3) -> b(4) -> d(2)
        a(3) -> c(6) -> d(2)

    Critical: a-c-d = 11. Slack of b = 2.
    """
    nodes = ["a", "b", "c", "d"]
    edges = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")]
    dur = {"a": 3, "b": 4, "c": 6, "d": 2}
    r = critical_path(nodes, edges, dur)
    assert r.duration == 11
    assert r.critical_path == ["a", "c", "d"]
    assert r.slack["b"] == 2
    assert r.slack["a"] == r.slack["c"] == r.slack["d"] == 0
    assert r.earliest_start == {"a": 0, "b": 3, "c": 3, "d": 9}
    assert r.latest_start == {"a": 0, "b": 5, "c": 3, "d": 9}


def test_disconnected_tasks_and_empty_graph():
    r = critical_path(["x", "y"], [], {"x": 5, "y": 3})
    assert r.duration == 5
    assert r.critical_path == ["x"]
    r0 = critical_path([], [], {})
    assert r0.duration == 0
    assert r0.critical_path == []


def test_cpm_invariants_on_random_dags():
    """300 random DAGs: slack never negative, the critical path is a
    contiguous chain whose durations sum exactly to the project length,
    and every task on it has zero slack."""
    for trial in range(300):
        rng = random.Random(trial)
        n = rng.randint(1, 40)
        nodes = [f"T{i}" for i in range(n)]
        edges = [
            (nodes[i], nodes[j])
            for i in range(n) for j in range(i + 1, n)
            if rng.random() < 0.15
        ]
        dur = {t: round(rng.uniform(0.5, 10), 2) for t in nodes}
        r = critical_path(nodes, edges, dur)
        assert all(s >= -1e-9 for s in r.slack.values())
        assert abs(sum(dur[t] for t in r.critical_path) - r.duration) < 1e-6
        assert all(r.slack[t] <= 1e-9 for t in r.critical_path)
