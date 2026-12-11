# Goal T3: Logs screen — shared completion-only iteration totals

Third goal of the token-accounting series (T1–T3). Depends on T1
(the shared helper) and T2 (engine/runner semantics). Fixes the Logs
screen's independent recomputation of per-iteration token totals so
it uses the same shared calculation as the engine, and so the number
it shows is completion tokens, not the prompt-inclusive sum.

## Background

`ralphman/goals_api.py::_iteration_tokens` (~lines 153-183) re-sums
`usage.total_tokens` over the exported assistant events of one
`iter-NN.jsonl` and serves it as `iteration_tokens` in
`GET /api/runs/<id>`; `ralphman/static/js/runs.js` (~lines 123-175)
renders it as "N tokens" on each iteration list item. Two problems:

1. It sums `total_tokens` (= prompt + completion per call), so the
   running context is counted once per call — the same
   double-count as T2, on the read path.
2. It is a second, independent implementation of the calculation
   (the engine uses `prompt + completion` via `_usage_total`). The
   two agree only while providers report `total_tokens` as exactly
   `prompt + completion`; they diverge silently for providers with
   cache-discounted or reasoning-inclusive totals.

## What to build

1. **`ralphman/goals_api.py`:**
   - Replace the `total_tokens` summation in `_iteration_tokens`
     with the T1 shared helper: sum `completion_tokens` across the
     iteration's assistant events (peak-context, if wanted, is a
     max — not a sum — and is out of scope unless trivially added).
   - Keep the existing `None` contract: `None` when no assistant
     event carries usable usage (runs recorded before usage
     existed), so the UI hides the tokens part instead of showing a
     misleading zero.
   - Update the docstring (~lines 205-207) to describe
     completion-only semantics.

2. **Consistency check:** after T2, the goal DB's `iterations.tokens`
   (engine-recorded) and the Logs screen's recomputed
   `iteration_tokens` (from the exported JSONL) must agree for the
   same iteration. Add a test that runs the loop engine against a
   fake chat with known usage, exports the run, and asserts both
   numbers match.

3. **UI (`ralphman/static/js/runs.js`):** the iteration-list label
   (~lines 160-175) can stay "N tokens" or be clarified to
   "N out tokens" / "N generated tokens" — pick one, keep it
   consistent with the pipeline-step label in `board-pipeline.js`
   after T2. No behavioural change required beyond the label.

4. **Tests:** update any `goals_api` run-detail tests asserting
   `iteration_tokens` to completion-only expectations, including a
   growing-prompt case proving the prompt is not summed.

## Constraints

- Do not change the per-message usage readouts (`runs.js`
  `buildUsageMeta`, the chat meter) — single-call values are correct.
- Do not rewrite exported `.ralph` JSONL history; old runs keep
  their raw events and simply recompute correctly under the new
  formula.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The Logs screen's iteration token numbers are completion sums
  computed through the shared helper, agree with the engine-recorded
  `iterations.tokens` for the same iteration, and the tests prove
  both.
