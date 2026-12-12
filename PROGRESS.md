# Progress — Goal 78: Scheduler crash stamps the in-flight card

## Status: COMPLETE — verified, ready to commit

## What was done (this iteration finished the work)

### Production change (`ralphman/scheduler.py`)
- `Scheduler._stamp_inflight_card(exc)`: reads/clears
  `_current_card_id` under `self._lock`, moves the card to `failed`
  with `reason="scheduler"` and one-line error `"<ExcType>: <message>"`
  via `store.move_card` + `_set_card_fields(finished_at=...,
  exit_status="failed", error=...)`, publishes `card_moved` via
  `publish_card_moved`. Whole stamp wrapped in try/except — on
  failure logs `"could not stamp in-flight card <id>: <exc>"`.
- `_run` guard: calls `_stamp_inflight_card(exc)` (itself wrapped in
  try/except so a broken stamp can never crash the guard), then
  `logger.critical("scheduler thread died", exc_info=True)` and
  re-raise. Log keeps the full traceback; card gets the one-liner.
- `_run_card`: `_current_card_id` is NOT cleared in the worker
  `finally` (so the guard can stamp a runner death) and NOT cleared
  in the `_apply_result` except handler (the card is still in `wip`
  when apply crashes — the guard's stamp is correct there; a failed
  stamp on an already-failed card is harmless).
- `_apply_result`: clears `_current_card_id` only AFTER each
  lifecycle move succeeds (end of each branch), so a crash before/at
  the move leaves the marker set and the guard stamps the card.
- `recover()` untouched (startup backstop preserved).

### Bugs found and fixed this iteration
1. **Marker cleared too early**: `_apply_result` cleared the marker
   as its first statement, so the guard always found `None`. Fixed
   by clearing after each successful move (see above).
2. **Test race**: the card reaches `wip` before the worker thread
   starts, so `stop_current()` could fire while `_cancel_event` was
   still `None` (no-op) and the crash never happened. Tests now wait
   for `scheduler._cancel_event is not None` before `stop_current()`.
3. **Class-level stub signature**: patching `Scheduler._stamp_inflight_card`
   with a stub requires `(self, exc)` — the guard calls it as a bound
   method.

### Tests
- `ralphman/tests/test_scheduler_crash_stamp.py` (4 tests): all pass.
  1. crash with card in flight → `failed` + one-line error +
     `card_history` reason `"scheduler"` + `card_moved` published;
  2. stamp that raises → warning logged, guard does not propagate,
     thread still dies;
  3. direct best-effort check: raising store write → warning naming
     the card, card not moved;
  4. no card in flight → stamp finds nothing, only the log record.
- `ralphman/tests/test_subsystem_crash_logging.py` (12 tests): pass
  (updated last iteration to expect the stamped card).

## Full-suite verification
- `python -m unittest discover -s tests -p "test_*.py"` → 865 tests,
  2 failures: `test_coordinator_recovery.test_sink_events_publish_on_feature_and_board_channels`
  and `test_sse.test_chat_connection_receives_no_board_events`.
- **Both failures are pre-existing**: verified by `git stash -u` +
  full suite on the clean tree (861 tests, same 2 failures), then
  `git stash pop`. They are order-dependent event-bus tests that pass
  in isolation and are unrelated to the scheduler.

## Next step
Commit all changes with a descriptive message (goal fully achieved
and verified).
