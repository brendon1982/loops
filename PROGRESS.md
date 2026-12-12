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
- `ralphman/coordinator/core.py` (288 lines) — the `Coordinator`
  class: constructor, housekeeping thread lifecycle
  (`start`/`stop`/`_run`/`is_running`), and the small store/settings
  helpers; composes the two mixins below.
- `ralphman/coordinator/feature_state.py` (274 lines) — the
  `FeatureStateMixin`: scheduler hooks (`on_card_done`/`on_card_failed`),
  attention refresh, eligibility/ordering hooks, feature status
  transitions, crash recovery (`recover`).
- `ralphman/coordinator/pipeline.py` (356 lines) — the
  `PipelineMixin`: `run_pipeline` and the round execution (review
  steps → consolidation → materialization), the agent invocation
  seam, goal-text builders, and the `_CONSOLIDATION_PROMPT`.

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

Every module in the package is under 500 lines (largest: 356).
The class body is composed from the two mixins rather than split
into free functions, so the public class API (`Coordinator` with all
its methods, including the private ones tests monkeypatch) is
byte-for-byte the same surface as before.

## Current state / next step

The mixin split (feature_state/pipeline) was verified after the
first commit: coordinator tests (46 + 18) OK and the full suite
(1524 tests) PASS with the final layout. The mixin-split changes to
`core.py`, `feature_state.py`, `pipeline.py`, and `PROGRESS.md` are
still uncommitted in the working tree (the earlier commit contains
the pre-mixin layout). Next iteration: commit the working-tree
changes with a message describing the mixin split, then output
`<promise>COMPLETE</promise>`.