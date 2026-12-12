# Progress

## Goal: Split ralphman/scheduler_service.py — DONE

`ralphman/scheduler_service.py` (549 lines) was split into a
`ralphman/scheduler_service/` package. The old module file is deleted;
the package re-exports every public entry point from `__init__.py`, so
`import scheduler_service` and all attribute access are unchanged.

### New layout

- `scheduler_service/__init__.py` (83 lines) — re-exports + `__all__`.
- `scheduler_service/loop_runner.py` (147 lines) —
  `resolve_loop_instructions`, `_build_loop_settings`, `_run_card_loop`,
  `_detect_chat_shell`.
- `scheduler_service/services.py` (194 lines) — lazy service singletons
  (`get_scheduler`, `get_coordinator`, `get_pipeline_consumer`,
  `get_chat_consumer`, `get_watch_dispatcher`, `get_log_exporter`),
  start helpers, `_wire_coordinator_hooks`, `_stop_current_loop`.
- `scheduler_service/status.py` (65 lines) — `scheduler_status`,
  `coordinator_status_payload`, `_blocked_cards_payload`.
- `scheduler_service/lifecycle.py` (191 lines) — `scheduler_start/stop/
  stop_current`, `coordinator_start/stop`, `system_start/stop/status`.

No module exceeds 500 lines; no import sites needed changes (the
package keeps the same import name).

### Verification

- `tests.test_scheduler_service`, `tests.test_module_split`,
  `tests.test_scheduler`, `tests.test_board_sse`,
  `tests.test_coordinator_api`, `tests.test_consumer_shutdown_paths`:
  58 tests, all pass.
- `tests/test_file_size_guardrail.py`: removed
  `ralphman/scheduler_service.py` from ALLOWLIST; guardrail passes.
- Full suite (`python run_tests.py`): 1556 tests, only failure is
  `tools/test_tools_helpers` ("NO TESTS RAN"), which fails identically
  on the pre-change tree (verified via `git stash`) — pre-existing,
  unrelated to this refactor.
