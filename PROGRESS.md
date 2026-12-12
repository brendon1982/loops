# Progress — Goal 76: Crash visibility for long-running subsystem threads

## Status: COMPLETE — all tests pass, ready to commit

## What was done (across iterations)

### Production code
- `ralphman/scheduler.py`:
  - Module logger `ralphman.scheduler`.
  - `_run`: top-level `try/except BaseException` →
    `logger.critical("scheduler thread died", exc_info=True)` + re-raise
    (log-and-reraise policy documented in the docstring; no auto-restart).
  - `_run_card`: critical logs naming the card id for crashes in the
    worker run (todo->wip) and in `_apply_result` (wip->lifecycle), then
    re-raise.
  - `_run_in_worker`: loop-runner exceptions now logged at ERROR with
    card id + full traceback (previously only on the card row).
  - `recover()`: logs a WARNING naming the recovered card id and
    "cause unknown" before moving it to failed (canned RECOVERY_ERROR
    text on the card row unchanged).
- `ralphman/threaded_service.py` (base for pipeline consumer, chat
  consumer, watch dispatcher, log exporter): `_run` logs each raising
  work pass at ERROR with the subsystem name + traceback (swallow kept —
  loop survives), and a `BaseException` kills the thread after a
  CRITICAL "<subsystem> thread died" record + re-raise.
- `ralphman/coordinator/core.py`: `_run` per-step swallows now log ERROR
  with subsystem name + traceback; outer `BaseException` guard logs
  CRITICAL "coordinator thread died" + re-raise.
- `ralphman/board_api/cards.py`: `_card_poll_loop` wrapped in outer
  `BaseException` guard → CRITICAL "card poller thread died" + re-raise.
  Per-card `(OSError, sqlite3.Error)` swallow unchanged.
- `ralphman/pipeline_consumer.py` / `ralphman/chat_consumer.py`:
  per-item stderr prints replaced with `logger.error`/`logger.warning`
  (subsystem name + exc_info); per-item swallow kept.

### Tests
- New `ralphman/tests/test_subsystem_crash_logging.py` — 12 tests, all
  passing. Final fixes this iteration:
  - The two "kills the thread" tests now inject the crash via a raising
    `_apply_result` stub (the worker deliberately captures runner
    exceptions into the failed result — existing behavior — so a
    raising runner alone never escapes `_run_card`). They assert the
    thread dies, the critical record names the card id, and the card is
    left stranded in wip (recovery owns it).
  - `test_loop_runner_exception_is_logged_with_card_id` now asserts
    `KeyboardInterrupt` (what `_RaisingRunner` raises).
  - Consumer tests use real pass-counting wrappers; card poller test
    expects the `KeyboardInterrupt` to escape (guard re-raises).

## Verification
- `python -m unittest ralphman.tests.test_subsystem_crash_logging -v`
  → 12/12 OK.
- Affected existing suites (scheduler, scheduler_service,
  threaded_service_lifecycle, chat_classifier, consumer_shutdown_*,
  coordinator_*, board_sse, board_api_cards) → 127 tests OK.
- Full suite `python run_tests.py` → VERDICT: PASS
  (python: 145 modules, 1894 tests, 0 failures; js: 18 files, 0 failed).

## Notes
- Auto-restart of dead subsystem threads is out of scope (noted as
  future work in the `_run` docstring).
- Pre-existing workspace state (not from this goal): GOAL.md/PROGRESS.md
  modified, `goals/goal-76-subsystem-crash-visibility.md` deleted,
  untracked `goals/goal-79-*` / `goals/goal-80-*` files. These are
  included in the commit as-is since they predate this iteration.