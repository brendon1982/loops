# Goal 06: Log exporter (SQLite → filesystem sync)

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01–05 are done. This goal is Phase 6: the log exporter.

SQLite is the source of truth for loop events. This goal adds a sync
component that mirrors events out to the filesystem so the existing Logs
view (which reads `.ralph/`) keeps working and real file dates are
preserved.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- The exporter must never write to SQLite event rows — it only reads them
  and updates the `exported` high-water mark.
- Dependency-free: Python stdlib only.
- Idempotent and restart-safe: re-running after a crash must not duplicate
  or lose events.

## What to build

### 1. `ralphman/log_exporter.py`

- `LogExporter` class constructed with the board store (to enumerate goal
  DBs) and a target root (default: `<workspace>/.ralph`).
- For each goal DB with events past its `exported` high-water mark:
  - Append rows into `.ralph/<run-id>/iter-NN.jsonl`, matching the event
    format the current `ralph/` loop writes (inspect `ralph/context.py`
    `append_jsonl` and an existing run folder to match the shape).
  - Write `config.json` and the per-iteration system prompt files where
    the engine provides them (store them in the goal DB if not already —
    add a migration if needed).
  - Advance the `exported` high-water mark after each successful flush.
- Run mode: a daemon thread with a poll interval (like the scheduler),
  started/stopped with the server. Also expose a `flush_once()` for tests
  and manual use.

### 2. Server integration

- Start/stop the exporter alongside the scheduler in `server.py`.

### 3. Tests

- `ralphman/tests/test_log_exporter.py`:
  - events past the high-water mark are appended; already-exported events
    are not duplicated.
  - simulated crash mid-flush (reset high-water mark) re-exports safely.
  - output JSONL shape matches the existing `.ralph/` format closely
    enough that the Logs view can render it.

## Definition of done

- [ ] Exporter tests pass; existing suites still pass (no regressions).
- [ ] A loop run through the new system produces `.ralph/` output that the
      existing Logs view can browse.
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.
