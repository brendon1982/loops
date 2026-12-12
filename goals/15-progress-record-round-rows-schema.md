# Goal 15 — Progress record: round-scoped rows (schema + store API)

## Problem

The pipeline's per-feature progress record is a single-row text blob
(`progress(id=1, text, updated)` in the goal schema). Every review
round appends a `## Round N` section to the same string, so the
stored blob grows without bound across rounds — only the prompt view
is capped (head+tail truncation at `PROMPT_LIMIT`). A feature that
runs many rounds accumulates a large `text` value, and "condensing
older rounds" relies entirely on agent discipline.

This goal adds a `round` dimension to the record: one row per round,
with the store API scoped by round. The loop's goal DBs share the
same `GOAL_SCHEMA`, so the loop must keep working unchanged — its
record simply lives in round 1.

## Scope

1. **Schema migration** in `ralphman/migrations/goal_migrations.py`
   (next migration number after the current head):
   - Add a `round INTEGER NOT NULL DEFAULT 1` column to the
     `progress` table (or restructure to `progress(id, round, text,
     updated)` with `(id, round)` unique — pick whichever keeps the
     existing single-row reads simplest; the row id can stay 1 for
     round 1 and the round column can be the discriminator).
   - Existing rows default to round 1 — lossless, no content split
     required. Splitting an existing blob by `## Round N` headers is
     explicitly out of scope.
2. **`ProgressStore` API** (`ralphman/loop/progress_store.py`):
   - `read(round=None)`, `append(section, round=None)`,
     `replace(text, round=None)`, `read_for_prompt(round=None)`,
     `append_note(section)` (unchanged — notes go to round 1 / the
     default round).
   - `round=None` means "the concatenated view of all rounds, under
     `## Round N` headers" — this is the compatibility contract:
     every existing caller that passes no round must see exactly the
     text it sees today.
   - `_mutate` becomes round-scoped: read-modify-write of the target
     row inside one `BEGIN IMMEDIATE` transaction (keep the existing
     busy-timeout retry loop).
   - `read_for_prompt`'s head+tail truncation operates on the
     concatenated view; the head cut may snap to round boundaries
     (the existing `## ` section snapping already covers this if
     round headers are `## Round N`).
3. **Loop side: zero changes.** `ralphman/scheduler_service/
   loop_runner.py` opens `ProgressStore(goal_db)` and the loop
   engine/notes/state/steps call the existing no-round API. The
   round parameter must be optional everywhere so the loop is
   untouched. Verify, don't change.

## Compatibility contract (must hold)

- A store opened on a pre-migration database migrates on
  construction (the store already migrates `GOAL_SCHEMA` in
  `__init__`) and reads/writes round 1 as before.
- `test_coordinator_progress_record.py::
  test_record_persists_across_two_rounds` must pass unchanged — it
  asserts the concatenated view across rounds.
- `ralphman/loop/tests/test_progress_store.py` must pass unchanged.

## Tests

- New round-scoped tests in `ralphman/loop/tests/test_progress_store.py`:
  append to round 2 does not touch round 1; `read(round=1)` returns
  only round 1; `read()` (None) returns the concatenated view with
  `## Round N` headers; `replace(text, round=2)` rewrites only round
  2; `read_for_prompt` truncation on a multi-round record keeps the
  head+tail contract.
- Migration test: a database with an existing single-row record
  migrates and reads back identically (round 1).
- Run the full suite before completing (the migration touches the
  shared goal schema used by the loop's goal DBs).

## Out of scope

- Coordinator wiring (goal 16) and consolidation view changes
  (goal 17).
- A `step` dimension (per-agent records) — the record is per round,
  not per step; per-step is a future additive option, not this goal.
- Splitting existing blobs by round headers.

## Dependencies

- None. This is the foundation; goals 16-17 build on it.

## Loop budget

Target: ~10 iterations / ~50 steps. The migration and store changes
are small and mechanical; most of the budget is tests and the full
suite run.