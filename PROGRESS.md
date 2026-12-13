# Progress — Goal 33 (scheduler + coordinator health publishing)

## Done this iteration

- **Fixed the scheduler in-flight test** (`test_scheduler_health.py`):
  removed the wrong card-stamp assertions (a raising pass is caught by
  the per-pass handler, so the thread-death stamp guard never runs —
  the card stays in `wip`); now asserts `moved["column"] == "wip"`.
  Added a new test `test_thread_death_stamps_the_in_flight_card`
  covering the guard honestly: a `BaseException` from `_apply_result`
  escapes the per-pass handler, `_run` re-raises (`assertRaises`), the
  card is stamped `failed` with the real error, and the in-flight
  marker is cleared. **All 9 scheduler health tests pass.**
- **New `ralphman/tests/test_coordinator_health.py`** (9 tests, all
  pass): follows `CoordinatorTestBase` (WAL default, fake agent
  runner, temp-dir board db, network guard, default event log on every
  `events_log` module object). Drives `_run` synchronously (patched
  `_stop_event.wait` stops after one pass). Covers: heartbeat keys on
  a housekeeping pass (`is_running`, `current_feature_id`,
  `current_run_id`, `refresh_interval`, `passes_completed`), in-flight
  run surfaced verbatim, degraded when `refresh_attention` or
  `watch_sweep` raises (and both joined), no-bus = no publish, broken
  bus never breaks the pass, side-effect-free data reads, no-op
  publish helper.
  - Note: run these from the repo root as
    `python -m unittest ralphman.tests.test_coordinator_health` —
    `shared` only resolves with the repo root on sys.path.
- **Trimmed `ralphman/scheduler.py` to 499 lines** (limit 500):
  docstring/comment trims only (module docstring, `_run`,
  `_stamp_inflight_card`, `_run_in_worker`, outer-guard comment);
  removed a redundant `# -- internals --` banner. Verified with
  `tests/test_file_size_guardrail.py` (passes) and the scheduler
  health tests.
- **New `docs/health.md`**: bus architecture (report/bus/aggregator),
  publishing discipline, and the two settled decisions (loop workers
  surfaced as data; watchdog registry deliberately not used), plus a
  payload table.
- **Full suite PASSED**: `python run_tests_parallel.py` — 188
  modules, 2251 tests, 0 failures (wall ~26s).

## Current state

- Scheduler health: 9/9 pass. Coordinator health: 9/9 pass.
- `ralphman/scheduler.py`: 499 lines, guardrail green.
- Full suite green. Workspace uncommitted (per loop rules).
- `git status` also shows unrelated modified files
  (`tests/test_nudge_spec_source.py`, `tools/nudge.py`, deleted
  `goals/33-*.md` … `goals/36-*.md`, new `goals/future/`) — leave
  them alone; do not stage them.

## Remaining work

1. **Commit** the goal's changes only:
   `ralphman/scheduler.py`, `ralphman/scheduler_health.py`,
   `ralphman/scheduler_service/services.py`,
   `ralphman/coordinator/__init__.py`, `ralphman/coordinator/core.py`,
   `ralphman/coordinator/health.py`,
   `ralphman/tests/test_scheduler_health.py`,
   `ralphman/tests/test_coordinator_health.py`, `docs/health.md`,
   plus `GOAL.md`/`PROGRESS.md`. Exclude the unrelated files above.
2. Output `<promise>COMPLETE</promise>` after the commit.

## Verification state

- `python -m unittest ralphman.tests.test_scheduler_health` — 9/9 OK.
- `python -m unittest ralphman.tests.test_coordinator_health` — 9/9 OK.
- `python -m unittest tests.test_file_size_guardrail` — OK.
- `python run_tests_parallel.py` — VERDICT: PASS (2251 tests).

## Stuck

- Iteration: 7
- Identical results: 0 (all goal work done and verified; only the
  commit remains)
