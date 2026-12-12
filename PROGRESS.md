# Progress

## Goal: Split ralphman/board_api.py into route groups

### This iteration

- Diagnosed the `test_coordinator.PipelineEventPublishTest` failure
  flagged in the previous iteration: stashed the split and ran the full
  suite on the pre-split tree — the same test fails identically
  (`no pipeline_event publishes on the feature channel: []`). The
  failure is **pre-existing** and unrelated to the board_api split.
- Re-verified the split: `test_board_api` (62), `test_features_api`
  (33), `test_pipeline_api` (17), `test_module_split` (14) — all pass.
- Full suite from `ralphman/`: 798 tests, only the pre-existing
  coordinator failure.
- All `board_api/` modules are under 500 lines (max: routes.py at 421).

### Current state

The `ralphman/board_api/` package split is complete and verified:

- `_common.py` (138) — id validation, channel names, publish helpers,
  query parser, `board_module`/`sqlite_conn` resolution
- `goal_db.py` (144) — goal-DB text/event/iterations/progress readers
- `cards.py` (282) — card CRUD/move/stop + card-event poller
- `tags.py` (95) — card tags, links, comments
- `features.py` (250) — feature CRUD/move/stop/history + board history
- `pipeline.py` (130) — read-only pipeline views
- `routes.py` (421) — the `handle_*` HTTP route bodies
- `__init__.py` (156) — re-exports every public name the monolith had

Importers updated (`server.py`, `sse.py`, `coordinator.py`,
`processes.py`, `scheduler_service.py`, `tools/*`). The public
registration entry point is unchanged.

### Next step

Commit and finish.