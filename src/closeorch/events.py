"""Append-only close event log (SQLite).

Nothing is ever updated or deleted: starts, completions, and reopens
are appended facts, and any close can be replayed as of any moment.
That is the audit property a close process needs, and it is also what
makes "who reopened AP-030 and when" answerable six months later.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

VALID_EVENTS = ("started", "completed", "reopened")


class EventError(ValueError):
    pass


def normalize_timestamp(at: str) -> str:
    """Normalize an event timestamp to naive UTC ISO format.

    Close teams span timezones (a task started in New York can be
    completed from Pune), and mixing offset-aware and naive timestamps
    crashes datetime comparisons. Policy, applied at this boundary and
    documented in the README: timestamps carrying an offset are
    converted to UTC; naive timestamps are taken as already UTC. What
    is stored is always naive UTC, so every later comparison and
    duration is consistent.
    """
    try:
        ts = datetime.fromisoformat(at)
    except ValueError as exc:
        raise EventError(f"bad timestamp {at!r}, expected ISO format") from exc
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts.isoformat()


@dataclass
class TaskState:
    task_id: str
    status: str                   # pending | in_progress | done
    started_at: str | None
    completed_at: str | None
    actual_hours: float | None


class EventLog:
    def __init__(self, path: str | Path):
        self.con = sqlite3.connect(str(path))
        self.con.execute(
            """
            CREATE TABLE IF NOT EXISTS closes (
                close_id TEXT PRIMARY KEY,
                template_name TEXT NOT NULL,
                template_yaml TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self.con.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                close_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                event TEXT NOT NULL,
                at TEXT NOT NULL,
                actor TEXT NOT NULL
            )
            """
        )
        self.con.commit()

    def start_close(self, close_id: str, template_name: str, template_yaml: str) -> None:
        exists = self.con.execute(
            "SELECT 1 FROM closes WHERE close_id = ?", (close_id,)
        ).fetchone()
        if exists:
            raise EventError(f"close {close_id} already exists")
        self.con.execute(
            "INSERT INTO closes VALUES (?, ?, ?, datetime('now'))",
            (close_id, template_name, template_yaml),
        )
        self.con.commit()

    def get_close_template(self, close_id: str) -> str:
        row = self.con.execute(
            "SELECT template_yaml FROM closes WHERE close_id = ?", (close_id,)
        ).fetchone()
        if row is None:
            raise EventError(f"close {close_id} not found; run 'closeorch start' first")
        return row[0]

    def append(self, close_id: str, task_id: str, event: str, at: str,
               actor: str, known_tasks: set[str]) -> None:
        if event not in VALID_EVENTS:
            raise EventError(f"event must be one of {VALID_EVENTS}")
        if task_id not in known_tasks:
            raise EventError(f"unknown task {task_id} for close {close_id}")
        at = normalize_timestamp(at)
        ts = datetime.fromisoformat(at)

        state = self.task_states(close_id).get(task_id)
        if event == "started" and state and state.status != "pending":
            raise EventError(f"task {task_id} already {state.status}")
        if event == "completed":
            if state is None or state.status != "in_progress":
                raise EventError(f"task {task_id} cannot complete before starting")
            if state.started_at and ts < datetime.fromisoformat(state.started_at):
                raise EventError(
                    f"task {task_id} completion {at} is before its start {state.started_at}"
                )
        if event == "reopened" and (state is None or state.status != "done"):
            raise EventError(f"task {task_id} is not done; nothing to reopen")

        self.con.execute(
            "INSERT INTO events (close_id, task_id, event, at, actor) VALUES (?,?,?,?,?)",
            (close_id, task_id, event, at, actor),
        )
        self.con.commit()

    def task_states(self, close_id: str) -> dict[str, TaskState]:
        rows = self.con.execute(
            "SELECT task_id, event, at FROM events WHERE close_id = ? ORDER BY seq",
            (close_id,),
        ).fetchall()
        states: dict[str, TaskState] = {}
        for task_id, event, at in rows:
            st = states.get(task_id) or TaskState(task_id, "pending", None, None, None)
            if event == "started":
                st = TaskState(task_id, "in_progress", at, None, None)
            elif event == "completed":
                hours = (
                    (datetime.fromisoformat(at) - datetime.fromisoformat(st.started_at))
                    .total_seconds() / 3600.0
                ) if st.started_at else None
                st = TaskState(task_id, "done", st.started_at, at,
                               round(hours, 3) if hours is not None else None)
            elif event == "reopened":
                st = TaskState(task_id, "pending", None, None, None)
            states[task_id] = st
        return states

    def close(self) -> None:
        self.con.close()
