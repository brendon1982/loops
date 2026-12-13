# Progress — Goal 20: `goal_stop` tool

## Done this iteration

- **Fixed the dispatch test**: `test_all_six_dispatch_through_chat_registry`
  was patching `board_dispatch.goal_stop`, but the dispatch table captures
  the function at import time. Now patches `tools.goal_tools._resolve_scheduler`
  (the seam the dispatch path actually uses) to return the `FakeScheduler`.
  `tools.test_goal_tools` — 53 tests, all pass.
- **Full-suite fallout fixed**:
  - `ralphman/tests/test_chat_engine_tools.py`: tool count 37 -> 38
    (goal_stop added to the chat registry); added `goal_stop` to the
    name assertions.
  - **File-size guardrail**: `tools/test_goal_tools.py` was 529 lines.
    Split mechanically (repo precedent: `chat_engine_helpers.py`):
    - `tools/goal_tools_helpers.py` (new): `GoalToolTestCase` base +
      `FakeScheduler`.
    - `tools/test_goal_stop.py` (new): `GoalStopTests` (8 tests, moved
      verbatim).
    - `tools/test_goal_registry.py` (new): `SpecTextTests` +
      `RegistryDispatchTests` (moved verbatim).
    - `tools/test_goal_tools.py`: core CRUD tests only (302 lines).
    No tests deleted or merged; 53 tests still run (verified across the
    three modules).
- **Full suite green**: `python run_tests.py` — VERDICT: PASS, 176
  modules, 2143 tests, 0 failures — three consecutive runs.
  (`test_consumer_shutdown_dispatcher` failed once under load; it is a
  pre-existing timing-sensitive shutdown test untouched by this change —
  passes in isolation and in 3 subsequent full-suite runs.)
- **Docs check**: `docs/board-flow.md` does not describe the stop
  endpoint or tool; no doc update needed.

## Current state

All goal work is implemented and verified:
- `tools/goal_stop_support.py` (shared stop core), `goal_stop` tool,
  spec, dispatch, registry names, endpoint parity in
  `ralphman/board_api/cards.py`, tests, and the test-module split.
- Full suite passes (3x). Nothing left to fix.

## Next step

None — goal complete. Committed as `c5c4ad0` ("Goal 20: add
first-class goal_stop tool"). Full suite re-verified before the commit
(176 modules, 2143 tests, 0 failures). Unrelated untracked files
(`goals/`, `investigations/board iterations issue/`) were intentionally
left out of the commit.
