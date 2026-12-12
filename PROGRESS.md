# Progress: Split ralphman/watch_dispatcher.py

## Status: COMPLETE

## What was done

`ralphman/watch_dispatcher.py` (895 lines, ~43 methods) was split into a
`ralphman/watch_dispatcher/` package following the `ralphman/coordinator/`
precedent. Method bodies were moved verbatim (extracted by exact line
range from the original file — pure refactor, no behavior changes).

### New package layout

- `_common.py` (59 lines) — constants (`CONSUMER_NAME`, `POLL_INTERVAL`,
  `STOP_GRACE_TIMEOUT`, `HISTORY_ROWS`, `RELEVANT_TOPICS`,
  `_CARD_EVENTS`, `_FEATURE_EVENTS`) + the dual-import bootstrap for
  `events_log`, `turn_manager_module`, `watch_support`.
- `evaluation.py` (182 lines) — `EvaluationMixin`: `evaluate_goal`,
  `evaluate_feature`, `_goal_satisfied`, `_feature_satisfied`, `_fire`,
  `_expire`, `sweep`, `_pending_subscriptions`, `_pending_for`, `_card`,
  `_feature`.
- `delivery.py` (469 lines) — `DeliveryMixin`: `_deliver`, `_can_start`,
  `_worker_alive`, `_start_delivery`, `_remove_notification`,
  `_resume_worker`, `_resume`, `_register_completion`, `_enqueue`,
  `_drain`, `_spawn_wait_drain`, `_append_notification`, `_tool_name`,
  `_tool_arguments`, `_format_result`, `_safe_history`, `_deliver_fired`,
  `_fired_subscriptions`, `_delivered`, `_log_drop`.
- `core.py` (271 lines) — `WatchDispatcher(EvaluationMixin,
  DeliveryMixin)`: `__init__`, lifecycle (`turn_manager`, `is_running`,
  `start`, `stop`, `_run`), hook path (`consume_once`,
  `_evaluate_event`), `_log`. The original design docstring lives here.
- `__init__.py` (35 lines) — re-exports `WatchDispatcher`,
  `CONSUMER_NAME`, `POLL_INTERVAL`, `STOP_GRACE_TIMEOUT`, `HISTORY_ROWS`,
  `RELEVANT_TOPICS`, `events_log` (all consumers keep working:
  `scheduler_service.py` uses `watch_dispatcher_module.WatchDispatcher`
  and `watch_dispatcher.events_log`; tests import `WatchDispatcher` from
  `watch_dispatcher` in both import modes).

The old `ralphman/watch_dispatcher.py` was deleted. No other repo files
needed changes (paths.py/processes.py/server.py only touch the
`paths.watch_dispatcher` instance).

## Verification

- `python -m unittest ralphman.tests.test_watch_dispatcher
  ralphman.tests.test_consumer_shutdown ralphman.tests.test_module_split`
  — 33 tests, OK.
- Full suite `python run_tests.py --python-only` — 86 modules, 1524
  tests, 0 failures (VERDICT: PASS).
- No module exceeds 500 lines (max: delivery.py at 469).
