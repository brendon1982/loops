# Progress

## Goal 65: Fix pipeline step tokens — iteration count is not tokens — DONE

### Done this iteration

- `ralphman/agent/runner.py`:
  - `AgentResult` gained a `tokens: int | None = None` field (the run's
    summed usage, distinct from `iterations`).
  - `_AgentState` gained a running `tokens` total; `_run_iteration`
    accumulates `_usage_total(usage)` (imported from
    `ralphman.loop.engine`, the goal 64 helper) after each
    `model_message` emit, skipping missing/malformed usage.
  - Every return path now carries `tokens=state.tokens`: complete,
    empty-response failure, exception failure, iteration-cap failure,
    and `_stopped`.
- `ralphman/coordinator.py`: both `finish_pipeline_step` call sites
  (`_run_step`, `_run_consolidation`) now pass
  `tokens=getattr(result, "tokens", None)` instead of
  `result.iterations`, with a comment explaining the fix.
- `ralphman/board_api.py`: `_pipeline_step_payload` docstring now
  states `tokens` is the step's summed token usage (or None), never an
  iteration count.
- Tests added:
  - `ralphman/agent/tests/test_runner.py::TestResultTokenTotals` —
    total summed across model calls, spanning iterations, `None` when
    no usage, malformed usage skipped, and totals reported on the
    failed (empty / step cap / iteration cap) and stopped paths.
  - `ralphman/tests/test_coordinator.py::PipelineStepTokenTest` —
    `FakeResult` gained a `tokens` kwarg; two tests assert the stored
    `pipeline_steps.tokens` values are the runner's token totals
    (1200/1200/800, never the iteration count) and `None` when the
    runner reports no usage.

### Verified

- `python -m unittest ralphman.agent.tests.test_runner` → 25 tests OK.
- `python -m unittest ralphman.tests.test_coordinator` → 32 tests OK.
- Full suite `python run_tests.py` → **PASS** (all Python tests plus
  66 JS tests, 15/15 test files).
- JS side confirmed correct, no change needed:
  `board-pipeline.test.js`'s fixture already uses `tokens: 1200` /
  `tokens: 800` as token counts (with separate `steps: 4` / `steps: 2`),
  and `board-pipeline.js` renders `step.tokens + " tokens"` — the old
  bug was only in the coordinator writing iterations into that column.

### Done

Goal complete; committed.