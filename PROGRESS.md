# Progress

## Split ralphman/coordinator.py (DONE)

Split the 1,037-line `coordinator.py` (single ~34-method `Coordinator`
class) into a `ralphman/coordinator/` package, following the repo's
existing split convention (the `board_api/` package pattern):

- `ralphman/coordinator/__init__.py` (50 lines) — re-exports the full
  public API (`Coordinator`, `GOAL_TEXT_TEMPLATE`,
  `PIPELINE_INTERRUPTED_EVENT`, `RECOVERY_ERROR`, `REFRESH_INTERVAL`,
  `STOP_GRACE_TIMEOUT`, `events_log`) so every existing
  `import coordinator` / `from ralphman import coordinator` consumer
  (scheduler_service, tests, server) keeps working unchanged.
- `ralphman/coordinator/constants.py` (29 lines) — the shared
  constants.
- `ralphman/coordinator/defaults.py` (114 lines) — the production
  defaults for the injectable seams: `_default_agent_runner`,
  `_default_workspace`, `_default_settings`, `_resolve_pipeline`,
  `_max_pipeline_rounds`, `_build_loop_settings`, `_review_registry`,
  `_consolidation_registry`.
- `ralphman/coordinator/publishing.py` (111 lines) — the best-effort
  durable/SSE publish helpers: `publish_pipeline`,
  `publish_event_row`, `publish_reviewable`, `publish_interrupted`.
- `ralphman/coordinator/core.py` (860 lines) — the `Coordinator`
  class itself (lifecycle thread, crash recovery, scheduler hooks,
  eligibility/ordering, feature status transitions, pipeline
  execution, materialization) plus the `_CONSOLIDATION_PROMPT`.

Pure refactor: no behavior or API changes. The instance-level
`_publish_pipeline` / `_publish_event_row` methods are kept as thin
wrappers over the publishing helpers so instance monkeypatching in
tests keeps working. No import sites needed changes (the package
re-export surface matches the old module exactly, including the
`events_log` attribute the test helpers alias).

Verified:
- `python -m unittest ralphman.tests.test_coordinator_rollup
  ralphman.tests.test_coordinator_recovery
  ralphman.tests.test_coordinator_scheduling
  ralphman.tests.test_module_split` — 46 tests OK.
- `python -m unittest ralphman.tests.test_coordinator_api
  ralphman.tests.test_consumer_shutdown
  ralphman.tests.test_shutdown_drain` — 18 tests OK.
- Full suite (`python run_tests.py`): 86 modules, 1524 tests,
  0 failures — VERDICT: PASS.

Note: `core.py` is 860 lines — over the ~500-line target. The class
is one cohesive state machine (shared `self._lock` / `_stop_event` /
`_pipeline_lock` / `_current_*` state threaded through every method);
further splitting would fragment the class body without reducing
coupling. The constants/defaults/publishing extraction removed ~180
lines of module-level code; the remaining bulk is the class itself.