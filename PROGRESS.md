# Goal 35: Consumer shutdown integration — COMPLETE

## Status: DONE — full suite green (12/12 test files), committed

## Final iteration

1. **Fixed the flaky dispatcher-drain test** in
   `ralphman/tests/test_consumer_shutdown.py`
   (`DispatcherDrainTest.test_shutdown_with_pending_notification_
   leaves_recoverable_state`): the fire-vs-deliver race is now
   deterministic — the test monkeypatches the dispatcher's
   `_evaluate_event` to block (via an Event gate) after the
   subscription has been marked `fired` but before the notification
   pair is appended, so shutdown always lands in the exact
   mid-delivery window the goal 33 replay owns. Verified stable:
   the test passed 5 consecutive solo runs, and the module +
   `test_coordinator_api` pass together (13 tests OK).
2. **Deleted `debug_drain.py`** (scratch file, not committed).
3. **Full suite**: `python run_tests.py` — 12/12 test files passed.

## What was implemented (all verified by running tests)

1. **`ralphman/processes.py`** — `_shutdown_all_once()` has a bounded
   consumer-drain step: the coordinator is stopped FIRST (its `stop()`
   sets the cancel event + the `shutting_down` flag), then the
   pipeline consumer, watch dispatcher and chat consumer are stopped
   with a shared `CONSUMER_DRAIN_TIMEOUT = 5.0` budget (deadline-based
   per-consumer timeouts). The drain stays strictly before
   `chat_store.close()`; the existing sequence is otherwise unchanged.
2. **Bounded `stop()`** on `PipelineConsumer`, `WatchDispatcher`,
   `ChatConsumer` and `Coordinator`: default `STOP_GRACE_TIMEOUT = 5.0`
   per module; a thread still alive after the grace period is
   abandoned with a stderr log.
3. **`Coordinator` shutdown guard**: `_shutting_down` flag set by
   `stop()` (cleared by `start()`), checked in `run_pipeline`,
   `_run_pipeline_locked` and `_execute_round` — a cancelled run
   returns `"stopped"` WITHOUT writing `finish_pipeline_run`, so the
   run row stays `running` for Goal 33's `recover()`.
4. **`ralphman/tests/test_consumer_shutdown.py`** (new, 8 tests):
   dispatcher drain (recoverable pending/fired state + replay),
   dispatcher in-flight delivery (bounded exit), pipeline cancel
   (real `run_agent` + real `run_command` sleep subprocess: agent
   status `stopped`, subprocess killed, run left `running`, feature
   stays `reviewing`, `recover()` then fails the stale run),
   classification drain (bounded abandon + un-acked durable event
   retryable), ordering (no consumer thread alive when
   `chat_store.close()` runs), idempotency (`shutdown_all()` twice
   drains each consumer exactly once), and the full integration
   shutdown with all four consumers active.

## Test-run evidence

- `python -m unittest ralphman.tests.test_consumer_shutdown -v` — 8
  tests OK.
- `DispatcherDrainTest` solo — 5 consecutive runs OK (race fixed).
- `test_consumer_shutdown` + `test_coordinator_api` — 13 tests OK.
- `python run_tests.py` — 12/12 test files passed.