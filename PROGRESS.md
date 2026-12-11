# Progress — Goal T2: Loop engine + agent runner — completion-only token totals

## Status: COMPLETE (committed as 58fe7ef)

## What was done

- **`ralphman/loop/engine.py`**
  - Deleted `_usage_total` (the prompt-inclusive per-call sum).
  - The step loop now folds each call's usage through
    `shared.token_usage.accumulate` into a private
    `_token_total` accumulator (`{"prompt_max", "completion"}`);
    `state.iteration_tokens` is set to the accumulator's
    `completion` sum — the value written to `iterations.tokens`.
  - `state.iteration_tokens` is reset per iteration together with
    `_token_total`.
  - Updated the `LoopState.iteration_tokens` docstring to
    completion-only semantics.
- **`ralphman/agent/runner.py`**
  - Same replacement for the `state.tokens` accumulation; the raw
    accumulator lives in `_token_total`, `state.tokens` (and thus
    `AgentResult.tokens`) is the summed completion tokens.
  - Updated the `AgentResult.tokens` and `_AgentState.tokens`
    docstrings.
- **`ralphman/loop/sinks.py`** — `iteration_finish` docstrings
  (protocol, `MemorySink`, DB sink) now describe completion-only
  semantics.
- **Tests**
  - `ralphman/loop/tests/test_engine.py::TestIterationTokenTotals`
    expectations updated to completion sums (120→20, 470→70, etc.);
    added `test_growing_prompt_is_not_summed` (three calls with
    prompts 1000/2500/4000 and completions 30/40/50 → recorded 120,
    where the old arithmetic reported 7940).
  - `ralphman/agent/tests/test_runner.py::TestResultTokenTotals`
    updated (470→70, 40→10, malformed-skip 10→3, failed paths 5→1 /
    60→24 / 4→2, stopped 12→1). Note: the step-cap case actually
    makes 6 calls (the old comment "two calls" was wrong — verified
    against the pre-change code: 6 calls × 10 = 60), so completion
    sum is 6 × 4 = 24.
  - Malformed-usage-skip and no-usage-is-None cases kept.
  - Coordinator tests (`PipelineStepTokenTest`) assert pass-through
    of whatever the runner reports — no change needed.

## Decision: what `iterations.tokens` stores now

The column keeps its int shape and now stores the **sum of
completion tokens** across the iteration's model calls. Prompt tokens
are the running context (re-sent on every call) and are never summed;
the peak context size is tracked internally by the shared accumulator
(`prompt_max`) but deliberately not persisted — recording it would be
a schema change, out of scope for this goal. Old rows keep their
inflated values; no backfill.

## Verification

- `python -m unittest ralphman.loop.tests.test_engine ralphman.agent.tests.test_runner` — 60 tests OK.
- `python run_tests.py` — full suite PASS (16/16 files, js PASS).