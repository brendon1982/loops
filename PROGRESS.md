# Progress — Goal 37 (watch delivery replay loop)

## Status: COMPLETE — full suite green, ready to commit

## Done

1. **Migration 16** (`ralphman/migrations/board_schema_migrations.py`):
   `call_id TEXT` and `delivered_at REAL` (both nullable) added to
   `watch_subscriptions`; version assertions updated in the four
   migration/ack test modules.
2. **call_id plumbing** (no public signature/spec changes):
   `chat_engine/turn.py` → `tools/core/dispatch.py` (`tool_call_id`
   kwarg) → `tools/goal_watch.py` / `tools/feature_watch.py` (keyword
   param, not in the JSON TOOL_SPEC) → `watch_support.register_subscription`
   (stores it on the row).
3. **New module `ralphman/watch_dispatcher/replay.py`** (`ReplayMixin`):
   `_deliver_fired`, `_fired_subscriptions`, the three-step `_delivered`
   (delivered_at → call_id whole-array scan → target_id inference for
   legacy rows), `_infer_watch_call_id`, `_call_references_target`.
4. **`delivery.py`**: replay methods moved out; `_mark_delivered` sets
   `delivered_at` on the success path only; best-effort write logs at
   debug with `exc_info=True`.
5. **`core.py`**: `WatchDispatcher` inherits `ReplayMixin`; docstrings
   updated.

## This iteration

1. **Diagnosed the failing test** (`test_sweep_keeps_pending_sub_when_chat_read_is_broken`):
   the fire path (`evaluate_goal` → `_fire` → `_deliver` →
   `_start_delivery`) delivers inline in the same sweep and now records
   `delivered_at`, so the replay correctly counts 0 and the sweep
   returns 1. The old tail heuristic missed the inline delivery (the
   test never parked a watch call, so the tail check could never match)
   and double-delivered — the old `2` encoded the replay-loop bug
   itself. Updated the test's expectation to `1` with a comment proving
   the old `2` was the bug; no assertion weakened (the fire, status,
   resume, and turn-end assertions all remain).
2. **New tests added** (all passing):
   - `test_watch_dispatcher.py::test_repeated_sweeps_deliver_fired_subscription_exactly_once`
     — the loop regression: repeated `sweep()`/`_deliver_fired()` after
     one delivery (plus a later user message poisoning the old tail
     check) append exactly one result and request exactly one resume.
   - `test_watch_dispatcher_stop.py::test_legacy_fired_row_with_result_in_chat_is_not_redelivered`
     — NULL `call_id`/`delivered_at`, result found via target_id
     inference → not re-delivered.
   - `test_watch_dispatcher_stop.py::test_crash_window_call_id_scan_prevents_redelivery`
     — result appended, marker lost → call_id scan prevents re-delivery.
   - `watch_dispatcher_helpers.py::subscribe()` gained an optional
     `call_id` passthrough so tests exercise the new column.
3. **Full suite**: `python run_tests.py` → PASS (188 modules, 2254
   tests, 0 failures; js 20 files, 0 failed). The two sequential-only
   failures noted earlier did not appear under the parallel runner.

## Verification

- `python run_tests.py` (parallel runner): VERDICT PASS.
- All watch dispatcher modules pass: test_watch_dispatcher (14),
  test_watch_dispatcher_stop (8), test_watch_dispatcher_health (6).
- File sizes: delivery.py 442, replay.py 177, test_watch_dispatcher.py
  ~475, test_watch_dispatcher_stop.py ~270 — all under the 500-line
  guardrail.
