# Per-step progress-phase settings for the review pipeline

Add the settings plumbing for a per-step end-of-iteration progress phase,
mirroring the loop's `progressSteps` setting.

## 1. Settings schema (`ralphman/settings/validation.py` + `defaults.py`)

- Each `reviewPipeline` step gains an optional `progressSteps` (int,
  default 5, matching the loop's `DEFAULT_PROGRESS_STEPS`) — the number of
  steps reserved at the end of each iteration for updating the progress
  record instead of doing work.
- Validate: non-negative integer; `progressSteps` must be < `maxSteps`
  when both are set (otherwise the work phase is empty).
- Update the `reviewPipeline` defaults in `ralphman/settings/defaults.py`
  and the settings-parity test counterpart (ChannelParityTest in
  `ralphman/tests/test_settings_parity.py`) — `reviewPipeline` is
  server-side only, keep it that way.
- Also add a global `progressPromptLimit`-style cap for the reviewer
  record if needed (the loop's `progressPromptLimit` is 20000; reuse the
  same default).

## 2. Flow-through (`ralphman/coordinator/pipeline.py`)

- `_run_step` and `_run_consolidation` read `step.get("progressSteps")`
  and pass it to `_invoke_agent`, which forwards it to the agent runner as
  a new keyword (`progress_steps`). `None` means "no progress phase" until
  the runner-side goal lands — keep the runner signature accepting it with
  a default that preserves today's behavior.

## 3. Runner acceptance (`ralphman/agent/runner.py`)

Accept `progress_steps` in `run_agent` and store it on `_AgentState`. Do
NOT implement the phase logic yet (that is a later goal) — this goal only
lands the settings and the plumbing, with the runner ignoring the value
for now.

## Tests

Settings validation tests (defaults, bad values, `progressSteps >=
maxSteps` rejection), parity test update, and a coordinator test asserting
the step's `progressSteps` reaches the injected fake agent runner. Run the
full suite before completing.

## Dependencies

None — independent. Related to the runner split (the plumbing touches
`runner.py`, but the split goal is a pure refactor that can land in
either order).