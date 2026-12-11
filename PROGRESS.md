# Progress

## Goal 64: Wire per-iteration token totals into the iterations table — DONE

- `ralphman/loop/engine.py`:
  - `_RunState.iteration_tokens` holds the running per-iteration total;
    reset to `None` at the start of each iteration.
  - `_usage_total(usage)` sums `prompt_tokens + completion_tokens`,
    returning `None` for missing/malformed usage (skipped).
  - After each `model_message` emit, the call's usage total is added to
    `state.iteration_tokens`.
  - Both `iteration_finish` call sites (stopped path and normal path)
    now pass `tokens=state.iteration_tokens` (None when no call
    reported usage).
- `ralphman/board_api.py`: stale "tokens is currently always NULL"
  comments in `card_iterations` and `_read_goal_iterations` updated to
  describe the new behaviour.
- Tests: new `TestIterationTokenTotals` in
  `ralphman/loop/tests/test_engine.py` covering: total passed to
  `iteration_finish`, total spanning multiple steps in one iteration,
  `tokens=None` when no usage reported, malformed usage skipped, and
  totals reset between iterations.
- Agent runner left alone per the goal (its runs are not loop
  iterations).
- Verified: `python -m unittest ralphman.loop.tests.test_engine` (34
  tests OK) and full `python run_tests.py` → RESULT: PASS (js: PASS).