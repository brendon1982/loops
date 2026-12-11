# Goal T2: Loop engine + agent runner — completion-only token totals

Second goal of the token-accounting series (T1–T3). Depends on T1
(the shared helper). Fixes the two production accumulation sites that
sum `prompt_tokens` across model calls: the loop engine's per-
iteration total (written to the goal DB's `iterations.tokens`) and
the agent runner's per-run total (written to the pipeline step's
`tokens` column).

## Background

Two sites accumulate token totals with the same bug:

- `ralphman/loop/engine.py` — `_usage_total` (lines ~171-185) returns
  `prompt_tokens + completion_tokens` per call; the step loop
  (~lines 493-497) accumulates it into `state.iteration_tokens`,
  which `iteration_finish` writes to `iterations.tokens`
  (`ralphman/loop/sinks.py`). Surfaced via `board_api.card_iterations`
  / `_read_goal_iterations`.
- `ralphman/agent/runner.py` — the same accumulation into
  `state.tokens` (~lines 356-360), which becomes `AgentResult.tokens`
  and is written by `ralphman/coordinator.py` (~lines 720-726,
  758-763) into the pipeline step's `tokens` column, rendered by
  `ralphman/static/js/board-pipeline.js` (~lines 117-123).

Both inflate the number by an order of magnitude on long iterations
because each call re-sends the whole conversation.

## What to build

1. **Loop engine** (`ralphman/loop/engine.py`):
   - Replace `_usage_total` with the T1 shared helper
     (`call_usage` / `accumulate`).
   - `state.iteration_tokens` becomes the accumulator dict
     (`{"prompt_max": ..., "completion": ...}`) or keeps a simple
     shape — your call, but the value written to
     `iterations.tokens` must be **completion tokens summed across
     the iteration's calls**, never prompt-inclusive.
   - Decide and justify in the completion comment what the
     `iterations.tokens` column stores now (recommendation: the
     completion sum, keeping the column a single int; if you also
     want peak context recorded, that is a schema change — keep it
     out of this goal unless trivially additive).
   - Update the `LoopState.iteration_tokens` field docstring
     (~lines 84-88) and the `iteration_finish` docstrings in
     `ralphman/loop/sinks.py` to describe completion-only semantics.

2. **Agent runner** (`ralphman/agent/runner.py`):
   - Same replacement for the `state.tokens` accumulation
     (~lines 356-360); `AgentResult.tokens` becomes the run's summed
     completion tokens.
   - Update the `AgentResult.tokens` and `AgentState.tokens`
     docstrings (~lines 54-59, 76-78).

3. **Tests:**
   - Update `ralphman/agent/tests/test_runner.py::
     TestResultTokenTotals` — the expectations encode the old
     summing (e.g. `test_tokens_sum_across_every_model_call`
     asserts 120+350=470; under completion-only it is 20+50=70).
     Keep the malformed-usage-skip and no-usage-is-None cases.
   - Update the loop engine's iteration-token tests (goal 64
     tests) to completion-only expectations, including a
     growing-prompt case proving the prompt is not summed.
   - Any coordinator tests asserting `tokens` pass-through.

## Constraints

- Do not touch `ralphman/goals_api.py::_iteration_tokens` (that is
  T3) or the UI readouts (per-message usage lines are correct).
- No migration: the `iterations.tokens` and `pipeline_steps.tokens`
  columns keep their int shape; only the meaning of the recorded
  number changes. Old rows keep their inflated values — do not
  backfill or rewrite history.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Both accumulation sites use the shared helper; recorded iteration
  and pipeline-step token numbers are completion sums; docstrings
  and tests describe and assert the new semantics.
