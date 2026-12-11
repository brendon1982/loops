# Progress — Goal T1: Shared token-usage helper

## Status: COMPLETE (pending commit)

## What was done

- **Created `shared/token_usage.py`** — the single shared helper for
  iteration token totals:
  - `call_usage(usage) -> dict | None` — normalises one call's raw
    OpenAI-style usage dict into `{"prompt": int, "completion": int}`.
    Returns `None` for missing, malformed, or non-numeric usage
    (skip-don't-zero convention matching
    `ralphman/loop/engine.py::_usage_total`). `completion_tokens`
    defaults to 0 when absent; missing/non-numeric `prompt_tokens`
    makes the dict unusable. `total_tokens` is deliberately ignored
    (it double-counts the prompt across calls).
  - `accumulate(total, usage) -> dict | None` — folds one call into a
    running `{"prompt_max": int, "completion": int}` accumulator.
    `prompt_max` is the **max** prompt seen (peak context, never a
    sum); `completion` is the **sum** of completions. `None` when no
    call has reported usable usage. The accumulator is not mutated.
  - Docstrings explicitly state why prompt tokens are never summed
    (every call re-sends the whole conversation; summing counted the
    same tokens once per call — 26-step iteration reported ~450k vs
    ~26k real context) so the next reader does not "fix" it back.

- **Created `shared/tests/test_token_usage.py`** — 13 tests:
  - Full usage dict normalisation; `total_tokens` ignored.
  - `None` for missing dict, non-dict, missing `prompt_tokens`,
    non-numeric prompt/completion.
  - Growing-prompt regression case mirroring the real data
    (`.ralph/20261211-211831-976473`: step 1 prompt 2,572 → step 26
    prompt 26,134): asserts `prompt_max` is the largest prompt and
    `completion` is the sum, and that the old summing arithmetic
    would give a different (larger) number.
  - Shrinking prompt keeps the peak; unusable calls leave the
    accumulator unchanged; accumulator not mutated.

## Constraints honoured

- No caller changed: `ralphman/loop/engine.py::_usage_total` and all
  other consumers untouched (T2/T3 will wire them up).
- No stored-data or migration changes.

## Verification

- `python -m unittest shared.tests.test_token_usage -v` → 13 tests OK.
- `python run_tests.py` → RESULT: PASS (js: PASS), 16/16 files.
- `python run_tests_parallel.py` → RESULT: PASS (68 python modules,
  1460 tests, 0 failures) — includes `shared/tests/test_token_usage`.

## Next (T2/T3, not this goal)

- T2: replace `_usage_total` in `ralphman/loop/engine.py` and the
  agent runner with `shared.token_usage.accumulate`.
- T3: fix the Logs screen's recomputation.
