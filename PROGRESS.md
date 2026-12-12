# Progress: per-step progress-phase settings for the review pipeline

## Status: COMPLETE

All goal items landed and verified with the full suite
(`python run_tests.py`: 156 modules, 1991 tests, 0 failures; JS: 19
files, 0 failed).

## What landed

1. **Settings schema** (`ralphman/settings/validation.py`,
   `ralphman/settings/defaults.py`):
   - Per-step optional `progressSteps`: non-negative int (0 disables
     the phase), must be < the step's `maxSteps` when both are set.
   - Both default pipeline steps carry `"progressSteps":
     DEFAULT_PROGRESS_STEPS` (= 5, from `shared.constants`).
   - No new global cap: the reviewer record reuses the loop's
     `progressPromptLimit` (20000) — the goal said "if needed".
2. **Flow-through** (`ralphman/coordinator/pipeline.py`,
   `ralphman/coordinator/defaults.py`):
   - `_run_step` passes `progress_steps=step.get("progressSteps")`;
     `_run_consolidation` passes `progress_steps=None`.
   - `_invoke_agent` accepts `progress_steps` and forwards it to the
     runner; `_default_agent_runner` accepts and forwards it to
     `run_agent`.
3. **Runner acceptance** (`ralphman/agent/runner.py`):
   - `run_agent` accepts `progress_steps: int | None = None` and stores
     it on `_AgentState` (new field, documented as ignored for now —
     phase logic is a later goal).
4. **Tests**:
   - `test_settings_validation.py`: bad types, negative, zero allowed,
     `>= maxSteps` rejection, `maxSteps - 1` accepted.
   - `test_settings_defaults.py`: default steps carry
     `progressSteps == 5`.
   - `test_coordinator_rollup.py::StepProgressStepsTest`: step's
     `progressSteps` reaches `FakeAgentRunner.calls[i]["progress_steps"]`
     (docs step and consolidation get `None`).
   - `ralphman/agent/tests/test_runner_caps.py`:
     `progress_steps=3` accepted, behavior unchanged.
   - `coordinator_helpers.py::FakeAgentRunner` records `progress_steps`.
   - Parity test: no change needed — `reviewPipeline` is server-side
     only and not covered by `ChannelParityTest`; suite passes.
5. **UI parity**: not included — the goal text does not mention the UI.

## Notes

- `nul` untracked file in the workspace is a stray Windows artifact,
  not part of this change; left alone.