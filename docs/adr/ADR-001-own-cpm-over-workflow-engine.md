# ADR-001: A from-scratch CPM over a workflow engine or graph library

Status: accepted

## Context

"Model the close as a DAG" immediately suggests reaching for Airflow or
Prefect, or at minimum networkx. The close, however, is not a compute
pipeline: tasks are humans reconciling accounts and signing off
packages. Nothing here schedules or executes anything; the tool's job
is to answer three questions a close manager actually asks: what can
start right now, which chain of tasks decides how long the close takes,
and which tasks stretched it last month.

## Options considered

1. Airflow or Prefect.
   Pros: battle-tested DAG semantics, UI, scheduling.
   Cons: they execute code on triggers, which is precisely what a
   human sign-off process is not; running a scheduler service so a
   controller can see a checklist is operational burden with zero
   analytical payoff, and neither ships Critical Path Method analytics,
   which is the actual point.
2. networkx for the graph algorithms.
   Pros: correct, one line for topological sort.
   Cons: CPM (earliest/latest starts, slack, critical chain) still has
   to be written by hand on top; importing a graph library to avoid 80
   lines of well-understood algorithm outsources the interesting part
   and keeps the boring part.
3. From-scratch Kahn topological sort plus CPM forward/backward pass
   (chosen).

## Decision

Option 3. About 80 lines in dag.py: Kahn's algorithm with the actual
cycle named in the error, then the classic CPM forward pass (earliest
start/finish), backward pass (latest start/finish), slack, and a
critical-chain walk.

## Consequences

- The algorithmic core is fully owned and testable: a hand-computed
  textbook case pins the arithmetic, and a 300-DAG randomized test
  enforces the CPM invariants (slack never negative, the critical path
  is a contiguous chain summing exactly to the project duration).
- Measured cost of the whole analyze path at 10,000 tasks: about 4
  seconds including process start and CSV writes, so no library would
  buy performance that matters at close-checklist scale (real closes
  are 40 to 400 tasks).
- If this ever needs to trigger actual jobs (a ledger export when a
  dependency completes), that is the moment a workflow engine enters,
  as a consumer of this tool's DAG, not a replacement for it.
