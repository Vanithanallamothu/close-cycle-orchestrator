# ADR-002: Append-only event log over a mutable status table

Status: accepted

## Context

Task state has to live somewhere. The obvious schema is a status table:
one row per task, UPDATE the status column as work progresses. The
alternative is an event log: started, completed, and reopened are
appended facts, and current state is derived by replay.

The close is a controls process. Six months later, the questions are
not "what is the status" but "who reopened AP-030 after sign-off, when,
and how long did the rework take". A mutable table cannot answer those;
it remembers only the last write.

## Options considered

1. Mutable status table.
   Pros: simplest queries, smallest storage.
   Cons: history is gone the moment it changes; auditability would need
   a parallel audit table, which is the event log wearing a disguise
   and twice the write paths.
2. Append-only event log (chosen).
   Pros: complete history by construction; any close can be replayed
   as of any timestamp; rework (reopen cycles) is visible and
   measurable; guards live at the append boundary, so invalid
   transitions (completing a task that never started, completion
   timestamps before starts) are rejected with reasons.
   Cons: state derivation is a replay, and timestamps become load-
   bearing, which surfaced the timezone bug described in the README.

## Decision

Append-only events table in SQLite, with the template YAML snapshotted
per close (the template can evolve without rewriting history). State
guards validate transitions at append time; timestamps are normalized
to UTC at the same boundary.

## Consequences

- Replay cost is irrelevant at close scale (hundreds of events), and
  the derived-state function is one screen of code with tests.
- The audit answer is a SELECT, not an apology.
- Storage grows forever, which for a monthly close of a few hundred
  events is decades of history in megabytes; no compaction needed.
