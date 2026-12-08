# Goal 03: In-server scheduler thread

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01 (storage) and 02 (`ralph2` engine) are done. This goal is Phase 3:
the scheduler.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- The scheduler is a daemon thread inside the RalphMan server process —
  NOT a subprocess. Nothing may be orphaned when the server shuts down.
- Dependency-free: Python stdlib only.
- Single loop for now: one card runs at a time.

## What to build

### 1. `ralphman/scheduler.py`

- `Scheduler` class constructed with a `BoardStore` and a loop-runner
  callable (injectable so tests can use a fake engine).
- `start()` / `stop()` / `is_running` / `current_card_id`.
- Main loop: poll the `todo` column, pick the card with the lowest
  `position`, move it to `wip` (set `started_at`), run the loop engine in
  the scheduler's control, then:
  - engine status `complete` → card moves to `done`, set `finished_at` and
    `exit_status='complete'`.
  - engine status `failed` → card moves to `failed`, set `finished_at`,
    `exit_status='failed'`, and `error`.
  - engine status `stopped` (user stop) → card moves to `failed`,
    `exit_status='stopped'`. The scheduler continues with the next to-do
    card.
- `stop_current()` — signal the running loop's cancel event (user stop of
  one loop; the scheduler itself keeps running).
- `stop()` — stop the scheduler; if a loop is running, cancel it and wait
  for it to finish before returning.
- **Crash recovery**: a `recover()` method called at server startup that
  moves any card left in `wip` to `failed` with an explanatory error
  ("loop died with server shutdown").

### 2. Server integration

- Wire the scheduler into `ralphman/server.py`: construct it with the real
  board store and the `ralph2` engine runner; call `recover()` at startup;
  call `stop()` during server shutdown so running loops are cancelled and
  tool subprocesses cleaned up.
- Expose minimal internal hooks for goal 04's API (status, start, stop,
  stop_current) — the HTTP endpoints themselves are goal 04.

### 3. Tests

- `ralphman/tests/test_scheduler.py` with a fake loop runner:
  - picks lowest-position to-do card, moves it to wip, runs it.
  - complete → done; failed → failed with error; stopped → failed.
  - scheduler continues after a stopped/failed card.
  - `stop()` cancels a running loop and waits.
  - `recover()` moves stale wip cards to failed.

## Definition of done

- [ ] Scheduler tests pass; existing suites still pass (no regressions).
- [ ] Server starts and shuts down cleanly with the scheduler wired in
      (manual smoke test with `--data-dir` temp dir).
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.
