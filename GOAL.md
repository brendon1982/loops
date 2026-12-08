# Goal 02: New loop engine `ralph2` with SQLite event sink

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goal 01 (board storage layer) is already done — `ralphman/board.py` and
`ralphman/board_migrations.py` exist. This goal is Phase 2: the new loop
engine.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package. Those are the frozen disaster-recovery path.
- The new engine lives in a new top-level package `ralph2/`.
- Reuse, don't copy: import `tools/` (registry, run_command, read_file,
  write_file, edit_file) and, where practical, the duplicate-detection
  ladder (`ralph/duplicates.py`) and prompt helpers. If importing from
  `ralph/` creates awkward coupling, copy the small pieces into `ralph2/`
  and note it in PROGRESS.md.
- The engine must never write to the filesystem for logging. All events go
  to an event sink interface.
- Dependency-free: Python stdlib only.

## What to build

### 1. Event sink interface (`ralph2/sinks.py`)

- `EventSink` protocol/base class with a method like
  `emit(iteration, kind, step, payload: dict, created: float)`.
- `SqliteEventSink` — writes rows into the goal database's `events` table
  (schema from goal 01) and tracks iteration rows in `iterations`.
- `MemorySink` — in-memory list sink for tests.

### 2. Loop engine (`ralph2/engine.py`)

Modelled on `ralph/main.py` + `ralph/iteration.py` but restructured:
- `run_loop(goal_text, workspace, sink, settings, cancel_event, ...)` runs
  iterations: build system prompt, send model turns, execute tools via the
  shared `tools/` registry, detect completion/blocked, run the progress
  phase.
- Emits events for: iteration start/finish, model message, tool call, tool
  result, duplicate-ladder warnings, progress notes, completion, blocked,
  error.
- **Cancellation**: checks a `threading.Event` between steps; when set, it
  terminates any running tool subprocess and returns exit status `stopped`.
- Returns a result object with `status` in `complete | failed | stopped`
  and an error message when applicable.

### 3. Tests (`ralph2/tests/` or `ralphman/tests/test_ralph2_*.py`)

- Engine runs against a fake model client (no network) and emits the
  expected event sequence to a `MemorySink`.
- Cancellation: setting the cancel event mid-run stops the loop and
  returns `stopped`.
- `SqliteEventSink` writes rows that round-trip through the goal DB.

## Definition of done

- [ ] New engine tests pass; existing suites still pass (no regressions).
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] The engine is importable and callable from Python with no CLI
      requirement yet (the scheduler will call it in goal 03).
- [ ] Update `PROGRESS.md` with what was done and any deviations.
