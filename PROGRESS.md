# PROGRESS

## Goal 24 — `iterations.steps` must be per-iteration, not cumulative

### Decision on semantics

`iterations.steps` means **steps taken in that iteration**. Evidence:
the column is rendered per iteration row in the goal dialog
(`board-goal-dialog.js`: `iter N · status · duration · "N steps"`), the
events table numbers `step` per iteration (it restarts at 1), and the
confirmed data showed iteration 2+ storing the sum of all prior
iterations. No reader depends on the cumulative value:

- stuck detection / duplicate ladder live in `loop/steps.py` and use the
  per-iteration loop variable `step`, never `state.steps`;
- the step cap is enforced by `for step in range(1, max_steps + 1)`,
  also per-iteration;
- `LoopResult` has no `steps` field at all;
- `AgentResult.steps` *is* consumed — `coordinator/pipeline.py` passes it
  to `store.finish_pipeline_step(...)` for the pipeline step row, which
  is one row per whole agent run, so it must stay run-wide.

### Change

Split the single counter into two, rather than resetting the one field
(the agent runner's `AgentResult.steps` needs the run-wide total):

- `loop/state.py` `_RunState`: added `iteration_steps` (per-iteration,
  reset each iteration); kept `steps` as the run-wide total.
- `loop/engine.py`: resets `state.iteration_steps = 0` at the top of
  each iteration (next to the existing `iteration_tokens` reset) and
  passes `steps=state.iteration_steps` to both `iteration_finish` calls.
- `loop/steps.py`: increments both `state.iteration_steps` and
  `state.steps` per step.
- `agent/runner.py` `_AgentState`: same split; resets
  `iteration_steps` per iteration, passes it to `iteration_finish`, and
  keeps `state.steps` (run-wide) for `AgentResult.steps`.
- `agent/steps.py`: increments both counters.

### Tests

- New `ralphman/loop/tests/test_engine_iteration_steps.py` (3 tests):
  per-iteration counts across two iterations, recorded count == highest
  event `step` in that iteration (and the sum == the model-message
  count), and step-limit enforcement unchanged.
- New `ralphman/agent/tests/test_runner_iteration_steps.py` (2 tests):
  same for the agent runner, plus `AgentResult.steps` still run-wide.
- `agent/tests/test_runner_progress_phase.py`: the `result.steps == 6`
  assertion is unchanged (still the run-wide total); only a clarifying
  comment was added.

### Verification

- `python run_tests.py` → VERDICT: PASS (178 modules, 2159 tests,
  0 failures; 19 JS files, 0 failed).
- Stuck detection and step-limit behaviour covered by the existing
  engine tests plus the new step-limit test; all green.
