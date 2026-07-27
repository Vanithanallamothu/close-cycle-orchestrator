from __future__ import annotations

import pytest

from closeorch.events import EventError, EventLog, normalize_timestamp
from closeorch.template import TemplateError, load_template

MINI = """
name: mini-close
tasks:
  - {id: A, name: Task A, owner: u1, area: GL, sla_hours: 2}
  - {id: B, name: Task B, owner: u2, area: GL, sla_hours: 3, depends_on: [A]}
"""


def write(tmp_path, text):
    p = tmp_path / "t.yml"
    p.write_text(text)
    return p


def test_template_loads(tmp_path):
    t = load_template(write(tmp_path, MINI))
    assert set(t.tasks) == {"A", "B"}
    assert t.edges == [("A", "B")]


def test_template_unknown_dependency(tmp_path):
    bad = MINI.replace("[A]", "[ZZ]")
    with pytest.raises(TemplateError, match="unknown tasks"):
        load_template(write(tmp_path, bad))


def test_template_duplicate_id(tmp_path):
    bad = MINI.replace("id: B", "id: A")
    with pytest.raises(TemplateError, match="duplicate task id"):
        load_template(write(tmp_path, bad))


def test_template_bad_sla(tmp_path):
    bad = MINI.replace("sla_hours: 2", "sla_hours: -1")
    with pytest.raises(TemplateError, match="positive"):
        load_template(write(tmp_path, bad))


def test_template_missing_fields(tmp_path):
    with pytest.raises(TemplateError, match="missing fields"):
        load_template(write(tmp_path, "name: x\ntasks:\n  - {id: A}\n"))


def test_normalize_timestamp_policy():
    # IST offset converts to UTC; naive passes through as UTC.
    assert normalize_timestamp("2025-07-01T19:30+05:30") == "2025-07-01T14:00:00"
    assert normalize_timestamp("2025-07-01T09:00") == "2025-07-01T09:00:00"
    with pytest.raises(EventError, match="bad timestamp"):
        normalize_timestamp("yesterday-ish")


@pytest.fixture
def log(tmp_path):
    lg = EventLog(tmp_path / "close.db")
    lg.start_close("2025-06", "mini-close", MINI)
    yield lg
    lg.close()


TASKS = {"A", "B"}


def test_event_lifecycle_and_duration(log):
    log.append("2025-06", "A", "started", "2025-07-01T09:00", "u1", TASKS)
    log.append("2025-06", "A", "completed", "2025-07-01T19:30+05:30", "u2", TASKS)
    st = log.task_states("2025-06")["A"]
    assert st.status == "done"
    assert st.actual_hours == 5.0   # 09:00 UTC -> 14:00 UTC


def test_event_guards(log):
    with pytest.raises(EventError, match="cannot complete before starting"):
        log.append("2025-06", "A", "completed", "2025-07-01T10:00", "u1", TASKS)
    log.append("2025-06", "A", "started", "2025-07-01T09:00", "u1", TASKS)
    with pytest.raises(EventError, match="already in_progress"):
        log.append("2025-06", "A", "started", "2025-07-01T09:30", "u1", TASKS)
    with pytest.raises(EventError, match="before its start"):
        log.append("2025-06", "A", "completed", "2025-07-01T08:00", "u1", TASKS)
    with pytest.raises(EventError, match="unknown task"):
        log.append("2025-06", "ZZ", "started", "2025-07-01T09:00", "u1", TASKS)
    with pytest.raises(EventError, match="not done"):
        log.append("2025-06", "B", "reopened", "2025-07-01T09:00", "u1", TASKS)


def test_reopen_resets_state(log):
    log.append("2025-06", "A", "started", "2025-07-01T09:00", "u1", TASKS)
    log.append("2025-06", "A", "completed", "2025-07-01T11:00", "u1", TASKS)
    log.append("2025-06", "A", "reopened", "2025-07-02T09:00", "controller", TASKS)
    assert log.task_states("2025-06")["A"].status == "pending"


def test_duplicate_close_rejected(log):
    with pytest.raises(EventError, match="already exists"):
        log.start_close("2025-06", "mini-close", MINI)
