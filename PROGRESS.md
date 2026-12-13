# Progress — Goal 30 (watch_dispatcher health publishing)

## Status: COMPLETE

## This iteration

Fixed the pending-count failure and landed the goal.

### Diagnosis of the 3 failing tests

1. **`NameError: name 'watch_support' is not defined`** in
   `_health_data` — `core.py` used `watch_support.STATUS_PENDING`
   without importing it (the mixin modules import it from `._common`,
   but `core.py` did not). Fixed by adding `watch_support` to the
   `._common` import list in `core.py`.
2. **Work-pass test expected `pending_subscriptions == 0`** but the
   subscription stayed pending: the test published a `card_moved`
   event without moving the card, and the default condition is
   `any` (goal leaves `wip`) — a card created in `todo` does not
   satisfy it. Fixed the test (not the code): move the card to
   `done` before publishing, so the pass genuinely fires the
   subscription.

### Verification

- `python -m unittest ralphman.tests.test_watch_dispatcher_health -v`
  — 6 tests, all pass.
- `python -m unittest ralphman.tests.test_watch_dispatcher
  ralphman.tests.test_watch_dispatcher_stop` — 19 tests, pass.
- Full suite `python run_tests_parallel.py` — 184 modules, 2217
  tests, 0 failures. VERDICT: PASS.

## Summary of the change

- `ralphman/watch_dispatcher/core.py` — health publishing wired:
  `health_bus` constructor arg passed to `ThreadedService`
  (subsystem `watch-dispatcher`); `_last_processed_seq` /
  `_last_pass_acked` bookkeeping; `_health_data()` returning
  `cursor`, `latest_seq`, `lag`, `last_processed_seq`, `jobs_acked`,
  `pending_subscriptions`, `queued_notifications` (lookup failures
  degrade to `None`, logged at debug).
- `ralphman/scheduler_service/services.py` — `get_watch_dispatcher()`
  passes `health_bus=paths.health_bus` from `get_health_aggregator()`.
- `ralphman/tests/test_watch_dispatcher_health.py` — new test module
  (6 tests): heartbeat keys on a work pass, empty pass, pending
  count, degraded detail, no-bus no-op, broken-bus isolation.
