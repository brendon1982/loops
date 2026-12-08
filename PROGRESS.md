# Goal 03: In-server scheduler thread — DONE

## What was built

### `ralphman/scheduler.py`
- `Scheduler(store, loop_runner, poll_interval)` — daemon thread, single
  loop at a time. Injectable runner so tests use a fake engine.
- `start()` / `stop()` / `is_running` / `current_card_id` /
  `stop_current()`.
- Main loop: polls `todo`, picks lowest `position`, moves to `wip`
  (sets `started_at`), runs the engine on a worker thread with a
  per-run cancel event, then applies the lifecycle contract:
  - `complete` → `done` (`finished_at`, `exit_status='complete'`)
  - `failed` → `failed` (`finished_at`, `exit_status='failed'`, `error`)
  - `stopped` → `failed` (`exit_status='stopped'`); scheduler continues
- `stop()` cancels any running loop and joins before returning —
  nothing orphaned.
- `recover()` moves stale `wip` cards to `failed` with error
  "loop died with server shutdown" (reason `recovery`).
- Runner exceptions are caught and reported as `failed` results.

### Server integration (`ralphman/server.py`)
- `get_board_store()` / `get_scheduler()` lazy construction;
  `configure()` stops any running scheduler and rebuilds the store.
- `_run_card_loop()` — production runner wiring the ralph2 engine
  (goal text from the card's goal DB, `SqliteEventSink`, settings from
  the settings store, cancel event passed through).
- `main()` calls `get_scheduler().recover()` at startup;
  `shutdown_all()` calls `scheduler.stop()` so running loops are
  cancelled and tool subprocesses cleaned up.
- Goal 04 hooks: `scheduler_status()`, `scheduler_start()`,
  `scheduler_stop()`, `scheduler_stop_current()`.

## Verification
- `python -m unittest ralphman.tests.test_scheduler` — 14 tests OK
  (selection, lifecycle complete/failed/stopped, continuation after
  stopped/failed, runner exception, stop/stop_current, recover).
- Full Python suite: 253 tests OK, no regressions.
- Manual smoke test: seeded a stale `wip` card in a temp `--data-dir`,
  started the server (HTTP 200), shut it down; the card was moved to
  `failed` with `exit_status='failed'`, error "loop died with server
  shutdown", `finished_at` set.
- `ralph/` and `ralph_feeder.py` untouched. (`goals/03-scheduler.md`
  deletion is the loop harness consuming the goal file, not an edit.)

## Definition of done
- [x] Scheduler tests pass; existing suites still pass.
- [x] Server starts and shuts down cleanly with scheduler wired in.
- [x] `ralph/`, `ralph_feeder.py`, other goal files untouched.
- [x] PROGRESS.md updated.