# close-cycle-orchestrator

**Month-end close task engine: the close as a dependency DAG with a from-scratch Critical Path Method, an append-only event log, and analytics that name the tasks that actually stretched your close (10,000-task analysis in 4 seconds).**

![CI](https://github.com/Vanithanallamothu/close-cycle-orchestrator/actions/workflows/ci.yml/badge.svg)
![Coverage](https://img.shields.io/badge/coverage-97%25-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)
![CPM](https://img.shields.io/badge/10k--task_CPM-4.0s_p50_measured-informational)

## What this solves

- Every finance team runs the close from a checklist spreadsheet that knows task status but not task structure; this models the dependencies, so "what can start right now" and "what is blocking us" are computed answers, not standup questions.
- The critical path IS the close duration: the tool computes it from SLAs (the best possible close) and from actual completion times (the close you really had), and names the tasks that stretched it.
- The event log is append-only, so "who reopened AP-030 after sign-off and how long did rework take" is a query six months later, not an archaeology project.

## Why this exists

Ask any controller how long the close takes and you get a number of days. Ask which tasks decide that number and the room gets quiet, because the close lives in a spreadsheet with owners and checkmarks but no dependency structure. Without structure, close acceleration becomes guesswork: teams push on tasks with plenty of slack while the true critical chain (typically subledger close, intercompany matching, consolidation, sign-off) sits untouched.

close-cycle-orchestrator treats the close as what it is: a project schedule that repeats monthly. A YAML template, the artifact a controller can review and sign off, defines tasks with owners, areas, SLA hours, and dependencies. Each close instance is started from a template snapshot, and analysts log started/completed/reopened events as they work, from any timezone (timestamps are normalized to UTC at the boundary, a lesson learned the hard way; see the war story). The analytics answer the retro questions with numbers: planned critical path versus actual, per-task slack (how long a task can slip before it delays the close), and a bottleneck ranking that weights SLA overruns by whether the task sat on the critical chain.

The Critical Path Method implementation is written from scratch in about 80 lines (Kahn's topological sort, forward and backward passes, slack, critical-chain walk) and defended by a hand-computed textbook case plus a 300-DAG randomized invariant test. That is a deliberate choice over Airflow or networkx, argued in ADR-001: the close is humans signing off work, not compute jobs to schedule.

## Architecture

```mermaid
flowchart LR
    T[close template YAML\ntasks, owners, SLAs, deps] --> V[template.py\nschema + unknown-dep + cycle checks]
    V -->|reject with named cycle| X[exit 1]
    V --> S[(SQLite\ncloses: template snapshot\nevents: append-only log)]
    E[closeorch log\nstarted / completed / reopened] --> G{event guards\nvalid transition?\nUTC-normalized time?}
    G -->|no| X2[rejected with reason]
    G --> S
    S --> A[analytics.py\nCPM planned vs actual\nslack, bottlenecks, readiness]
    A --> O1[critical_path.csv]
    A --> O2[bottlenecks.csv]
    A --> O3[task_slack.csv]
    A --> O4[status: ready / blocked / late]
```

## Tech stack

| Technology | Role in this project | Why chosen here |
|---|---|---|
| Python 3.10+ | Engine, CLI | The CPM passes read like the textbook algorithm they implement |
| PyYAML | Close templates | The template is a reviewable, versionable controls artifact, not code |
| SQLite (stdlib) | Closes + append-only events | One file per finance team; replayable history; zero infrastructure (ADR-002) |
| Own CPM (no graph library) | Critical path, slack, bottlenecks | 80 lines that are the entire point of the tool (ADR-001) |
| pytest + pytest-cov | 19 tests, 97% measured coverage | Includes a hand-computed CPM case and a 300-DAG randomized invariant test |
| ruff + GitHub Actions | Lint and tests on 3.10/3.11/3.12 | Keeps every push honest |

## Quickstart

Prerequisites: Python 3.10+, pip, git.

```bash
git clone https://github.com/Vanithanallamothu/close-cycle-orchestrator.git
cd close-cycle-orchestrator
pip install -e ".[dev]"

# validate the bundled 39-task banking close template
closeorch validate --template templates/banking_close.yml

# start a close and log some work
closeorch start --db close.db --close 2025-06 --template templates/banking_close.yml
closeorch log --db close.db --close 2025-06 --task AP-010 --event started \
    --at 2025-07-01T09:00 --actor you
closeorch log --db close.db --close 2025-06 --task AP-010 --event completed \
    --at 2025-07-01T14:30 --actor you

# what can start right now, what is blocked, on what
closeorch status --db close.db --close 2025-06

# critical path, slack, and bottleneck reports
closeorch analyze --db close.db --close 2025-06 --output-dir out/
cat out/bottlenecks.csv

# run the tests
pytest --cov=closeorch
```

## Performance under load

Methodology: `benchmark/run_benchmark.py` generates layered templates (the shape real close checklists have) at 100, 1,000, and 10,000 tasks, then times the full `analyze` command (process start, template parse, planned and actual CPM, slack, bottlenecks, CSV writes) 5 times per size on a 2-CPU Linux container, Python 3.11. Raw output in `benchmark/results/throughput.json`.

```mermaid
xychart-beta
    title "Full analyze wall clock vs close size (5 runs per size)"
    x-axis ["100 tasks", "1,000 tasks", "10,000 tasks"]
    y-axis "seconds" 0 --> 5
    line "p50" [0.10, 0.40, 4.01]
    line "p99" [0.10, 0.43, 4.10]
```

| Tasks | Edges | p50 | p95 | p99 |
|---|---|---|---|---|
| 100 | 173 | 0.10 s | 0.10 s | 0.10 s |
| 1,000 | 1,912 | 0.40 s | 0.42 s | 0.43 s |
| 10,000 | 19,858 | 4.01 s | 4.10 s | 4.10 s |

Honest context: real close checklists run 40 to 400 tasks, so the tool operates two orders of magnitude below its measured ceiling. The 10k point exists to show where the knee would be: growth is slightly superlinear there because the YAML template parse dominates, not the CPM passes; a real 10k-task deployment would move templates to a database table and keep the algorithms unchanged.

## Architecture decisions

Two ADRs in [docs/adr/](docs/adr/):

- [ADR-001: A from-scratch CPM over a workflow engine or graph library](docs/adr/ADR-001-own-cpm-over-workflow-engine.md). The close is humans signing off work, not compute jobs; the 80 lines of CPM are the product, not plumbing to outsource.
- [ADR-002: Append-only event log over a mutable status table](docs/adr/ADR-002-append-only-event-log.md). In a controls process, "who reopened what, when" must be a query, and only an event log can answer it.

## Intentionally out of scope

- No notifications (Slack/Teams/email). Trigger: more than two close cycles tracked by a real team, at which point "IC-020 is now ready" pings earn their keep.
- No web UI. The CSVs load into Excel and Power BI, which is where close managers already live; a UI before adoption is decoration.
- No automatic task execution. If a task should trigger a system job, that belongs in a workflow engine consuming this tool's DAG (the reversal condition in ADR-001).
- No cross-close trending yet: each analysis is per close instance. The event log already holds everything needed; see Future work.

## Security and compliance

- No secrets, no network calls: the tool reads YAML and writes SQLite and CSVs locally.
- The event log is the audit artifact: append-only, actor-attributed, UTC-normalized. Treat the .db file with the same handling as the close binder it supports.
- Task names and owners are organizational metadata, not financial data; no amounts ever enter this tool.
- CI runs lint and tests only, with default GitHub token scope.

## Failure modes

| Failure | Detection | Behavior | Recovery |
|---|---|---|---|
| Dependency cycle in template | Kahn's algorithm on validate/start | Exit 1 with the actual cycle listed (A -> B -> C -> A) | Fix the template; validate is cheap and offline |
| Unknown or self dependency, bad SLA, duplicate ids | Template validation | Exit 1 naming task and problem | Fix the template |
| Completing a task that never started | Event guard at append | Rejected with reason; log unchanged | Log the start first, or correct the task id |
| Completion timestamp before start | Event guard | Rejected; prevents negative durations from corrupting analytics | Check the timestamp; the guard message names both times |
| Mixed-timezone event logging | UTC normalization at the boundary | Aware timestamps convert to UTC, naive are taken as UTC; stored history is uniform | None needed; see war story |
| Reopening a task that is not done | Event guard | Rejected with reason | Only done tasks reopen |
| Close started twice | Uniqueness check | Rejected: a close's template snapshot is immutable | Use a new close id or a new db |
| Analysis with no events yet | Analytics fallback | Actual CPM equals planned (SLA-based); no crash, clearly identical outputs | Expected before work starts |

## Hardest problem solved

The event log worked perfectly until I simulated the team that would actually use it. A close in a global finance organization is logged from more than one timezone by definition: the AR cutoff is confirmed from New York, and the same task's completion is logged from Pune. My adversarial test did exactly that, a start logged as naive local time and a completion logged as `2025-07-01T19:30+05:30`, and the append crashed with `TypeError: can't compare offset-naive and offset-aware datetimes` inside the guard that checks completions against starts.

The root cause is that Python refuses to order aware and naive datetimes, and my design had quietly assumed one team in one timezone, an assumption the actual candidate resume (Mastercard India, Wells Fargo US) contradicts. The tempting fix was to catch the TypeError and compare naively, which would have turned a crash into silently wrong durations: 19:30 IST is 14:00 UTC, and treating it as 19:30 produces a 10.5-hour task that actually took 5.

The real fix is a policy applied at the log boundary (commit 20a5a85): timestamps carrying an offset are converted to UTC, naive timestamps are documented as taken-as-UTC, and storage is always naive UTC, so every later comparison and duration is consistent. The event guards then keep protecting the analytics: the completed-before-started check now compares normalized times, and the test suite pins the exact IST example with its correct 5.0-hour duration. The general lesson: timestamps become load-bearing the moment history is your product, and a timezone policy is not an edge case, it is part of the data model.

## Future work

- Cross-close trending: close duration, critical path composition, and per-owner overrun rates across months, straight from the event logs that already exist.
- What-if analysis: recompute the critical path with a proposed SLA change to show which investments actually shorten the close (the slack table already identifies where investment is wasted).
- Notifications when tasks become ready, once the adoption trigger in the scope section is met.
- Template diffing between close cycles, so process changes are visible in review.
- First metric to watch in real use: actual close duration versus planned critical path, month over month; convergence means the SLAs are honest, divergence names the team's next retro topic.
