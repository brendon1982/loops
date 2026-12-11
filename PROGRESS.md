# Goal 33 progress

## Done (complete)

- **`ralphman/events_log.py`**: added `oldest_seq()`, `list_consumers()`,
  `EventLog.reset_lagging_cursors()` (startup cursor hygiene: clamps every
  cursor behind the pruned window to `oldest_seq - 1`, returns
  `{consumer: {from, to}}`) and the module-level `reset_lagging_cursors()`
  helper. Documented the new `pipeline.interrupted` topic in the taxonomy.
- **`ralphman/coordinator.py`**: `recover()` now (a) runs the cursor
  hygiene first (best-effort), (b) publishes a durable
  `pipeline.interrupted` event per stale run directly on `events_log`
  (feature channel + board channel `{type, data}`), keeping the existing
  failed + attention semantics (Option A — no auto re-queue). New constant
  `PIPELINE_INTERRUPTED_EVENT = "pipeline.interrupted"`.
- **`ralphman/watch_dispatcher.py`**: added `_deliver_fired()` (delivery
  replay: fired subscriptions whose chat tail is not a watch notification
  pair are re-delivered exactly once; the message pair is the delivery
  marker), wired into `start()` (before the consumer thread) and `sweep()`.
- **Tests added**:
  - `test_coordinator.py`: `test_recovery_publishes_pipeline_interrupted_event`,
    `test_recovery_resets_lagging_consumer_cursors`.
  - `test_events_log.py`: `test_reset_lagging_cursors_resets_per_policy`.
  - `test_watch_dispatcher.py`:
    `test_restart_between_fire_and_delivery_delivers_exactly_once`.

## Fixes this iteration

1. **Interrupted-event test failure** — root cause confirmed: the test
   aliases `coordinator_module.events_log` (the coordinator's module
   object), but `board_api._publish_pipeline` uses board_api's *own*
   `events_log` import (a distinct module object with its own
   `_default_log`), so the publish landed on the wrong default log and
   raised no exception (the fallback never ran). Fix: `_publish_interrupted`
   now publishes directly via `events_log.publish` (single code path, no
   board_api indirection) — the durable row is the point of the event.
2. **Cursor hygiene test** — two corrections:
   - `prune()` with `max_rows=1` deletes only 1 row (the OFFSET-1 cap
     keeps the newest row), not 2.
   - The stored cursor is reset to `oldest_seq - 1` (= 1), not 2; the
     read-time clamp (`_clamp_cursor`) is what makes the consumer
     re-read from the oldest surviving row. Assertions updated to
     `get_cursor == 1` and read rows `[2]`.

## Verification

- `python -m unittest ralphman.tests.test_coordinator` — 30 tests OK.
- `python -m unittest ralphman.tests.test_watch_dispatcher ralphman.tests.test_events_log`
  — 24 tests OK.
- Full suite `python run_tests.py` — **12/12 test files passed**.

## Status

Goal 33 complete. All scope items implemented and tested:
notification replay (exactly-once delivery after restart), interrupted-run
semantics (Option A: failed + attention + durable `pipeline.interrupted`
event), startup cursor hygiene, and no regressions in existing `recover()`
behaviour.