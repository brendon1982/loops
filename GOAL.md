# Goal 13 — Fix the coordinator test event-log leak (top-level `events_log` never set)

## Problem

Coordinator tests still write durable event rows into the real
`ralphman/data/board.db`. The pasted evidence (seq 83304/83305,
`feature-pipeline_run_finished` + board mirror, featureId
`afbdec20946c419695b4dbe56162c831`, runId 1, round 1, outcome clean)
is test-generated: the feature id does not exist in the features
table, and the events are pipeline run events from coordinator
pipeline tests.

Root cause (confirmed by running the actual imports):

1. `coordinator_helpers.CoordinatorTestBase.setUp` sets the default
   event log on two objects: `coordinator_module.events_log` (the
   package-qualified twin `ralphman.events_log`) and
   `_pkg_events_log` (also the twin). It **never sets the top-level
   `events_log` module**.
2. `board_api._common` binds the **top-level** `events_log`
   (verified: `board_api._common.events_log is events_log` → True).
   The helper's own comment says the helper's alias and
   `board_api._common` "bind the *top-level* `events_log` object" —
   but the helper only sets the twin, not the top-level.
3. Leak path: coordinator pipeline → `publishing.publish_pipeline` →
   `board_api_module._publish_pipeline` → `events_log.publish` →
   `get_default_log()` on the **top-level** module → lazily creates
   `EventLog()` over `paths.BOARD_DB_FILE` = real
   `ralphman/data/board.db`.
4. Verified by simulation: after `CoordinatorTestBase.setUp`,
   `board_api._common.get_default_log().db_path` resolves to the
   real `ralphman/data/board.db`.

This explains the `feature-pipeline_*`, `feature-proposal_materialized`,
`board`-channel mirror, `goal.transition`, and `card_moved` events
landing in the real database — all published via
`board_api._publish_pipeline` / `_publish_board` /
`_publish_goal_transition`, all of which use the top-level
`events_log`.

## Scope

1. **Fix `coordinator_helpers.CoordinatorTestBase`**
   (`ralphman/tests/coordinator_helpers.py`): in `setUp`, also set
   the default log on the **top-level** `events_log` module (the one
   `board_api._common` binds), alongside the existing twin sets. In
   `tearDown`, clear it the same way. One import + two lines each.
2. **Audit the other test bases for the same gap.** Any test base
   that sets the default log on the twin but not the top-level (or
   vice versa) has the same leak. Check at minimum:
   `scheduler_helpers.py` (sets top-level — verify it also covers
   the twin if needed), `db_template.py`, `board_api` test bases,
   `consumer_shutdown` bases. The invariant: **every test base that
   can trigger a publish must set the default log on every
   `events_log` module object that production code can bind** —
   top-level `events_log`, `ralphman.events_log` (the twin), and any
   other alias.
3. **Add a regression test** that would have caught this: a test
   that runs a coordinator pipeline publish and asserts the durable
   row landed in the test's temp `board.db`, not the real one. The
   simplest form: in a `CoordinatorTestBase` subclass, trigger a
   pipeline publish, then assert
   `board_api._common.events_log.get_default_log().db_path` is the
   temp path (or that the real data dir's `board.db` mtime/size is
   unchanged). Keep it cheap — no full pipeline run needed if a
   direct `board_api._publish_pipeline` call suffices.

## Compatibility contract

- The fix is test-only; no production code changes.
- Existing coordinator tests must pass unchanged (the temp log is
  already correct for the twin; adding the top-level set only
  redirects publishes that were leaking).
- `test_coordinator_progress_record.py::
  test_record_persists_across_two_rounds` and the rest of the
  coordinator suite must stay green.

## Tests

- New regression test (see scope item 3).
- Run the full coordinator test modules
  (`test_coordinator_*.py`) plus `test_board_api_*.py` before
  completing.
- Run the full suite before completing.

## Out of scope

- Stripping the guardrail (separate goal 14).
- The progress-record round work (goals 14-16 in `goals/future/`).

## Dependencies

- None. This is the root-cause fix for the observed leak.

## Loop budget

Target: ~10 iterations / ~50 steps. The fix is two lines; most of
the budget is the audit of other test bases and the regression test.