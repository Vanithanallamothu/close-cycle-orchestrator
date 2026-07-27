"""Close template loading and validation.

A close template is YAML: one entry per task with owner, area, an SLA in
hours, and dependencies. Templates are the reviewable artifact: the
controller signs off on the template, and every close instance is
started from a specific template version.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


class TemplateError(ValueError):
    pass


@dataclass
class Task:
    task_id: str
    name: str
    owner: str
    area: str
    sla_hours: float
    depends_on: list[str] = field(default_factory=list)


@dataclass
class Template:
    name: str
    tasks: dict[str, Task]

    @property
    def edges(self) -> list[tuple[str, str]]:
        return [(dep, t.task_id) for t in self.tasks.values() for dep in t.depends_on]


def load_template(path: str | Path) -> Template:
    p = Path(path)
    if not p.exists():
        raise TemplateError(f"template not found: {p}")
    raw = yaml.safe_load(p.read_text())
    if not isinstance(raw, dict) or "tasks" not in raw:
        raise TemplateError("template must be a mapping with a 'tasks' list")
    name = str(raw.get("name", p.stem))

    tasks: dict[str, Task] = {}
    for i, entry in enumerate(raw["tasks"]):
        if not isinstance(entry, dict):
            raise TemplateError(f"task #{i} is not a mapping")
        missing = {"id", "name", "owner", "area", "sla_hours"} - set(entry)
        if missing:
            raise TemplateError(f"task #{i} missing fields: {sorted(missing)}")
        tid = str(entry["id"])
        if tid in tasks:
            raise TemplateError(f"duplicate task id: {tid}")
        try:
            sla = float(entry["sla_hours"])
        except (TypeError, ValueError) as exc:
            raise TemplateError(f"task {tid}: sla_hours must be numeric") from exc
        if sla <= 0:
            raise TemplateError(f"task {tid}: sla_hours must be positive")
        deps = entry.get("depends_on", []) or []
        if not isinstance(deps, list):
            raise TemplateError(f"task {tid}: depends_on must be a list")
        tasks[tid] = Task(
            task_id=tid, name=str(entry["name"]), owner=str(entry["owner"]),
            area=str(entry["area"]), sla_hours=sla,
            depends_on=[str(d) for d in deps],
        )

    for t in tasks.values():
        unknown = [d for d in t.depends_on if d not in tasks]
        if unknown:
            raise TemplateError(f"task {t.task_id} depends on unknown tasks: {unknown}")
        if t.task_id in t.depends_on:
            raise TemplateError(f"task {t.task_id} depends on itself")
    return Template(name=name, tasks=tasks)
