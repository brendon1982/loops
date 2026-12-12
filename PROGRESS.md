# Progress

## Split ralphman/tests/test_coordinator.py (DONE)

Split the 1,045-line / 32-test `test_coordinator.py` into per-area
modules, following the repo's existing split convention (the
`chat_engine_helpers.py` pattern):

- `ralphman/tests/coordinator_helpers.py` (188 lines) — shared
  fixtures: `FakeResult`, `FakeAgentRunner`, `CoordinatorTestBase`
  (setUp/tearDown, make_feature/make_card/wait_for/start_* helpers),
  plus the sys.path/import bootstrap and re-exported coordinator
  constants.
- `ralphman/tests/test_coordinator_rollup.py` (369 lines, 12 tests) —
  RollupTest, PipelineStepTokenTest, RoundCapTest, FailureFlagTest.
- `ralphman/tests/test_coordinator_scheduling.py` (218 lines, 10
  tests) — EligibilityTest, SchedulerIntegrationTest.
- `ralphman/tests/test_coordinator_recovery.py` (358 lines, 10 tests) —
  RecoveryTest, StoppedCoordinatorTest, HandoffTest,
  PipelineEventPublishTest.

All test names and assertions unchanged; original file deleted.

Verified: `python -m unittest ralphman.tests.test_coordinator_rollup
ralphman.tests.test_coordinator_scheduling
ralphman.tests.test_coordinator_recovery` → Ran 32 tests, OK (same
count as the pre-split baseline). Test discovery in `run_tests.py` is
glob-based (`test_*.py`), so no runner changes were needed.
