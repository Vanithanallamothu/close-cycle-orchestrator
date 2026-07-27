from __future__ import annotations

import csv
import json
from pathlib import Path

from closeorch.analytics import write_analysis
from closeorch.cli import main
from closeorch.events import EventLog
from closeorch.template import load_template

REPO_ROOT = Path(__file__).resolve().parents[1]
BANKING = REPO_ROOT / "templates" / "banking_close.yml"


def test_banking_template_planned_duration(tmp_path):
    """The 39-task example template has a hand-verified planned critical
    path of 73 hours through AR -> GL-010 -> IC -> CO -> FP -> CT -> RP."""
    template = load_template(BANKING)
    summary = write_analysis(tmp_path, template, {})
    assert summary["planned_duration_hours"] == 73.0
    assert summary["planned_critical_path"][0] == "AR-010"
    assert summary["planned_critical_path"][-1] == "RP-030"
    assert summary["tasks_total"] == 39


def test_bottleneck_ranking_prefers_critical_path(tmp_path):
    template = load_template(BANKING)
    log = EventLog(tmp_path / "c.db")
    log.start_close("m", "banking", BANKING.read_text())
    tasks = set(template.tasks)
    # IC-020 (critical, sla 8) takes 20h; TR-020 (non-critical, sla 10) takes 30h.
    log.append("m", "IC-010", "started", "2025-07-01T00:00", "u", tasks)
    log.append("m", "IC-010", "completed", "2025-07-01T04:00", "u", tasks)
    log.append("m", "IC-020", "started", "2025-07-01T04:00", "u", tasks)
    log.append("m", "IC-020", "completed", "2025-07-02T00:00", "u", tasks)
    log.append("m", "TR-010", "started", "2025-07-01T00:00", "u", tasks)
    log.append("m", "TR-010", "completed", "2025-07-01T02:00", "u", tasks)
    log.append("m", "TR-020", "started", "2025-07-01T02:00", "u", tasks)
    log.append("m", "TR-020", "completed", "2025-07-02T08:00", "u", tasks)

    summary = write_analysis(tmp_path / "out", template, log.task_states("m"))
    with (tmp_path / "out" / "bottlenecks.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["task_id"] == "IC-020"          # critical-path overrun first
    assert rows[0]["on_critical_path"] == "True"
    assert {r["task_id"] for r in rows} == {"IC-020", "TR-020"}
    assert summary["actual_duration_hours"] > summary["planned_duration_hours"]


def test_cli_full_workflow(tmp_path, capsys):
    db = str(tmp_path / "close.db")
    assert main(["validate", "--template", str(BANKING)]) == 0
    assert main(["start", "--db", db, "--close", "2025-06",
                 "--template", str(BANKING)]) == 0
    assert main(["log", "--db", db, "--close", "2025-06", "--task", "AP-010",
                 "--event", "started", "--at", "2025-07-01T09:00",
                 "--actor", "nvn"]) == 0
    assert main(["status", "--db", db, "--close", "2025-06"]) == 0
    rows = json.loads(capsys.readouterr().out)
    by_id = {r["task_id"]: r for r in rows}
    assert by_id["AP-010"]["status"] == "in_progress"
    assert by_id["AP-020"]["status"] == "blocked"
    assert by_id["AR-010"]["status"] == "ready"

    assert main(["analyze", "--db", db, "--close", "2025-06",
                 "--output-dir", str(tmp_path / "out")]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["planned_duration_hours"] == 73.0
    assert (tmp_path / "out" / "critical_path.csv").exists()
    assert (tmp_path / "out" / "task_slack.csv").exists()


def test_cli_error_paths(tmp_path):
    db = str(tmp_path / "close.db")
    assert main(["validate", "--template", str(tmp_path / "missing.yml")]) == 1
    cyclic = tmp_path / "cyclic.yml"
    cyclic.write_text(
        "name: c\ntasks:\n"
        "  - {id: A, name: a, owner: u, area: GL, sla_hours: 1, depends_on: [B]}\n"
        "  - {id: B, name: b, owner: u, area: GL, sla_hours: 1, depends_on: [A]}\n"
    )
    assert main(["validate", "--template", str(cyclic)]) == 1
    assert main(["log", "--db", db, "--close", "nope", "--task", "X",
                 "--event", "started", "--at", "2025-07-01T09:00",
                 "--actor", "u"]) == 1
