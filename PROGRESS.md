# Progress — coordinator test event-log leak

## Iteration 2 — fix implemented, regression test added, full suite green

### Changes

1. **`ralphman/tests/coordinator_helpers.py`** (the fix):
   - Added `import events_log as _top_events_log` (the top-level module
     object `board_api._common` binds), with a comment explaining the
     leak path (`board_api._publish_pipeline` → top-level default log →
     real `ralphman/data/board.db`).
   - `setUp`: `_top_events_log.set_default_log(self.log)` alongside the
     existing twin sets.
   - `tearDown`: `_top_events_log.set_default_log(None)` alongside the
     existing clears.

2. **`ralphman/tests/test_coordinator_publishing.py`** (regression test,
   scope item 3): new `PublishLeakRegressionTest` (a
   `CoordinatorTestBase` subclass):
   - Asserts `board_api._common.events_log.get_default_log().db_path`
     (plus the helper's twin aliases) equals `self.board_path` after
     `setUp` — this is exactly the assertion that failed before the fix.
   - Calls `publishing.publish_pipeline(...)` for real and reads the
     durable rows back from the temp log: one `pipeline_step` row on
     the `feature-<id>` channel and one on the `board` mirror channel.
   - Note: durable rows use the `type` key (not `event_type`) —
     `recent_rows` returns `{seq, channel, type, payload, created}`.

### Verification

- `test_coordinator_publishing`: 4/4 pass (3 existing + 1 new).
- All `test_coordinator_*.py` (45 tests): OK.
- Full python suite (`python run_tests.py --python-only`, parallel
  runner): **PASS — 161 modules, 2030 tests, 0 failures** (one
  transient `test_board_sse` failure in an intermediate run did not
  reproduce; passes standalone and in the final full run).
- `tests/test_comment_reference_guardrail` initially failed on
  goal-number references in PROGRESS.md (this file); reworded and it
  passes.
- **Leak check**: recorded `MAX(seq)` in the real `ralphman/data/board.db`
  before/after running the coordinator suite in-process — zero rows
  written during the run (previously every pipeline test leaked
  `feature-pipeline_*` rows). The `unable to open database file`
  tracebacks in that harness are expected: background consumer threads
  poll after the temp dir is torn down; the tests themselves pass.
- Probe rows written to the real db while diagnosing were deleted
  (`channel='feature-probe'`, seq 83312/83313); `MAX(seq)` is back to
  83311.

### Audit result (from iteration 1, unchanged)

All other test bases already set the default log on every `events_log`
module object their production code can bind (scheduler_helpers,
board_api_helpers, consumer_shutdown_helpers, test_board_sse, chat
helpers, watchdog, db_template). No changes needed there.

### Status: COMPLETE

- Committed as `610129b` — "Fix coordinator test event-log leak: set
  default log on top-level events_log module" (includes the goal-file
  bookkeeping churn, consistent with prior goals' commits).
- Post-commit re-check: comment-reference guardrail OK,
  test_coordinator_publishing 4/4 OK.
- No remaining work for this goal. Next goal (if any): the
  guardrail-strip work in `goals/14-strip-data-dir-guardrail.md`.

## Iteration 1 — investigation complete, no code changes yet

### Root cause confirmed (by running the actual imports)

- `board_api/_common.py` does a plain `import events_log` (line 15) — it
  always binds the **top-level** `events_log` module object, never the
  `ralphman.events_log` twin.
- `coordinator/publishing.py` uses the dual-import try-branch, so it
  binds the **twin** (`ralphman.events_log`) when the parent dir is
  importable (test convention).
- `coordinator_helpers.CoordinatorTestBase.setUp` sets the default log
  on `coordinator_module.events_log` (the twin) and `_pkg_events_log`
  (also the twin) — **never on the top-level module**. So
  `board_api._publish_pipeline` (called via `publishing.publish_pipeline`)
  publishes through the top-level module's lazily-created default log →
  real `ralphman/data/board.db`. This is the leak.

### Audit of other test bases (same invariant: set default on every
events_log module object production code can bind)

- `scheduler_helpers.py`: sets top-level only; scheduler publishes go
  through `scheduler_publish.py` (top-level binding) — covered. OK.
- `board_api_helpers.py` (`BoardApiTestCase`): sets top-level only; all
  board_api publishes bind the top-level module — covered. OK.
- `consumer_shutdown_helpers.py`: loops over top-level + coordinator +
  pipeline_consumer + watch_dispatcher + chat_consumer aliases. OK.
- `test_board_sse.py`: sets top-level only; its publishes go through
  `board_api._publish_board` (top-level) — covered. OK.
- `test_chat_classifier*.py`: rebind the twin and set only that;
  `chat_classifier` uses the dual-import (twin) — covered. OK.
- `test_chat_rename.py`, `chat_endpoints_helpers.py`,
  `test_chat_classifier_logging.py`: set both top-level and twin. OK.
- `test_consumer_watchdog.py`: watchdog has no events_log usage. OK.
- `db_template.py`: no events_log usage. OK.