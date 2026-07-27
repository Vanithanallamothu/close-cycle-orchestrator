"""Command line interface.

    closeorch validate --template templates/banking_close.yml
    closeorch start    --db close.db --close 2025-06 --template templates/banking_close.yml
    closeorch log      --db close.db --close 2025-06 --task GL-050 \
                       --event completed --at "2025-07-02T14:30" --actor nvn
    closeorch status   --db close.db --close 2025-06
    closeorch analyze  --db close.db --close 2025-06 --output-dir out/
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import __version__
from .analytics import readiness, write_analysis
from .dag import CycleError, topological_order
from .events import EventError, EventLog
from .logging_setup import ctx, get_logger
from .template import TemplateError, load_template

logger = get_logger("closeorch")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="closeorch")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate a template: schema, deps, cycles")
    v.add_argument("--template", required=True)

    s = sub.add_parser("start", help="register a close from a template")
    s.add_argument("--db", required=True)
    s.add_argument("--close", required=True)
    s.add_argument("--template", required=True)

    lg = sub.add_parser("log", help="append a task event")
    lg.add_argument("--db", required=True)
    lg.add_argument("--close", required=True)
    lg.add_argument("--task", required=True)
    lg.add_argument("--event", required=True, choices=["started", "completed", "reopened"])
    lg.add_argument("--at", required=True, help="ISO timestamp, e.g. 2025-07-02T14:30")
    lg.add_argument("--actor", required=True)

    st = sub.add_parser("status", help="current readiness of every task")
    st.add_argument("--db", required=True)
    st.add_argument("--close", required=True)

    an = sub.add_parser("analyze", help="critical path, slack, bottleneck reports")
    an.add_argument("--db", required=True)
    an.add_argument("--close", required=True)
    an.add_argument("--output-dir", required=True)
    return p


def _load_close(db: str, close_id: str):
    log = EventLog(db)
    yaml_text = log.get_close_template(close_id)
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as fh:
        fh.write(yaml_text)
        tmp = fh.name
    template = load_template(tmp)
    Path(tmp).unlink()
    return log, template


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "validate":
            template = load_template(args.template)
            order = topological_order(list(template.tasks), template.edges)
            logger.info("template valid", extra=ctx(
                template=template.name, tasks=len(order)))
            return 0

        if args.command == "start":
            template = load_template(args.template)
            topological_order(list(template.tasks), template.edges)
            log = EventLog(args.db)
            log.start_close(args.close, template.name,
                            Path(args.template).read_text())
            logger.info("close started", extra=ctx(
                close=args.close, template=template.name, tasks=len(template.tasks)))
            return 0

        if args.command == "log":
            log, template = _load_close(args.db, args.close)
            log.append(args.close, args.task, args.event, args.at, args.actor,
                       known_tasks=set(template.tasks))
            logger.info("event recorded", extra=ctx(
                close=args.close, task=args.task, event=args.event, at=args.at))
            return 0

        if args.command == "status":
            log, template = _load_close(args.db, args.close)
            rows = readiness(template, log.task_states(args.close))
            print(json.dumps(rows, indent=2))
            counts: dict[str, int] = {}
            for r in rows:
                counts[r["status"]] = counts.get(r["status"], 0) + 1
            logger.info("status", extra=ctx(close=args.close, **counts))
            return 0

        if args.command == "analyze":
            log, template = _load_close(args.db, args.close)
            summary = write_analysis(args.output_dir, template,
                                     log.task_states(args.close))
            print(json.dumps(summary, indent=2))
            logger.info("analysis written", extra=ctx(
                close=args.close, output_dir=args.output_dir,
                planned=summary["planned_duration_hours"],
                actual=summary["actual_duration_hours"]))
            return 0
    except (TemplateError, EventError) as exc:
        logger.error("command failed", extra=ctx(error=str(exc)))
        return 1
    except CycleError as exc:
        logger.error("dependency cycle", extra=ctx(cycle=exc.cycle))
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
