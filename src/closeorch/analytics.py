"""Close analytics: planned vs actual critical path, bottlenecks, readiness.

planned: CPM over template SLA hours. Its duration is the best possible
close length if every task hits its SLA, and its critical path is the
chain the close manager must protect.

actual: CPM over actual durations (from the event log) where available,
SLA hours otherwise. Comparing the two answers the question that
matters in the close retro: which tasks actually stretched the close,
not just which tasks were late.

readiness: given current states, which tasks are ready to start (all
dependencies done), blocked (waiting on dependencies), in progress, or
late against SLA right now.
"""

from __future__ import annotations

import csv
from pathlib import Path

from .dag import CpmResult, critical_path
from .events import TaskState
from .template import Template


def planned_cpm(template: Template) -> CpmResult:
    nodes = list(template.tasks)
    durations = {tid: t.sla_hours for tid, t in template.tasks.items()}
    return critical_path(nodes, template.edges, durations)


def actual_cpm(template: Template, states: dict[str, TaskState]) -> CpmResult:
    nodes = list(template.tasks)
    durations = {}
    for tid, t in template.tasks.items():
        st = states.get(tid)
        durations[tid] = (
            st.actual_hours if st and st.actual_hours is not None else t.sla_hours
        )
    return critical_path(nodes, template.edges, durations)


def bottlenecks(template: Template, states: dict[str, TaskState],
                actual: CpmResult) -> list[dict]:
    """Tasks ranked by how much they stretched the close: overrun versus
    SLA, weighted by whether they sit on the actual critical path."""
    critical = set(actual.critical_path)
    out = []
    for tid, t in template.tasks.items():
        st = states.get(tid)
        if not st or st.actual_hours is None:
            continue
        overrun = st.actual_hours - t.sla_hours
        if overrun <= 0:
            continue
        out.append({
            "task_id": tid,
            "name": t.name,
            "owner": t.owner,
            "area": t.area,
            "sla_hours": t.sla_hours,
            "actual_hours": st.actual_hours,
            "overrun_hours": round(overrun, 3),
            "on_critical_path": tid in critical,
        })
    out.sort(key=lambda r: (not r["on_critical_path"], -r["overrun_hours"]))
    return out


def readiness(template: Template, states: dict[str, TaskState]) -> list[dict]:
    out = []
    for tid, t in template.tasks.items():
        st = states.get(tid)
        status = st.status if st else "pending"
        deps_done = all(
            (states.get(d) and states[d].status == "done") for d in t.depends_on
        )
        if status == "pending":
            derived = "ready" if deps_done else "blocked"
        else:
            derived = status
        waiting_on = [d for d in t.depends_on
                      if not (states.get(d) and states[d].status == "done")]
        out.append({
            "task_id": tid, "name": t.name, "owner": t.owner, "area": t.area,
            "status": derived, "waiting_on": ",".join(waiting_on),
            "sla_hours": t.sla_hours,
        })
    return out


def write_analysis(out_dir: str | Path, template: Template,
                   states: dict[str, TaskState]) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    planned = planned_cpm(template)
    actual = actual_cpm(template, states)
    necks = bottlenecks(template, states, actual)

    with (out / "critical_path.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["view", "position", "task_id", "name", "owner",
                    "duration_hours", "slack_hours"])
        for view, cpm in (("planned", planned), ("actual", actual)):
            durations = {
                tid: (states.get(tid).actual_hours
                      if view == "actual" and states.get(tid)
                      and states[tid].actual_hours is not None
                      else template.tasks[tid].sla_hours)
                for tid in template.tasks
            }
            for i, tid in enumerate(cpm.critical_path, 1):
                t = template.tasks[tid]
                w.writerow([view, i, tid, t.name, t.owner,
                            round(durations[tid], 3), round(cpm.slack[tid], 3)])

    with (out / "bottlenecks.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=[
            "task_id", "name", "owner", "area", "sla_hours", "actual_hours",
            "overrun_hours", "on_critical_path"])
        w.writeheader()
        w.writerows(necks)

    with (out / "task_slack.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["task_id", "name", "owner", "area", "sla_hours",
                    "earliest_start_h", "latest_start_h", "slack_hours"])
        for tid, t in template.tasks.items():
            w.writerow([tid, t.name, t.owner, t.area, t.sla_hours,
                        round(planned.earliest_start[tid], 3),
                        round(planned.latest_start[tid], 3),
                        round(planned.slack[tid], 3)])

    done = sum(1 for s in states.values() if s.status == "done")
    return {
        "planned_duration_hours": round(planned.duration, 3),
        "actual_duration_hours": round(actual.duration, 3),
        "planned_critical_path": planned.critical_path,
        "actual_critical_path": actual.critical_path,
        "critical_path_changed": planned.critical_path != actual.critical_path,
        "tasks_total": len(template.tasks),
        "tasks_done": done,
        "bottleneck_count": len(necks),
        "top_bottleneck": necks[0]["task_id"] if necks else None,
    }
