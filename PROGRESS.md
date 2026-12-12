# PROGRESS

## Iteration 1

- Split `ralphman/loop/tests/test_engine.py` (797 lines, 35 tests) into
  per-area modules; original file deleted.
  - `engine_test_base.py` — shared `EngineTestBase` fixture (workspace
    setup/teardown, `settings()` helper, `GOAL` constant).
  - `test_engine_iteration.py` — event sequence, cancellation, result
    object (TestEventSequence, TestCancellation, TestResultObject).
  - `test_engine_steps.py` — truncated tool calls, board path plumbing,
    instructions, default chat (TestTruncatedToolCall,
    TestBoardPathPlumbing, TestInstructions, TestDefaultChat).
  - `test_engine_progress_store.py` — progress-store path tests
    (TestProgressStorePath).
  - `test_engine_tokens.py` — usage in model_message and iteration
    token totals (TestUsageInModelMessage, TestIterationTokenTotals).
- All test names/assertions unchanged; every new module is under 500
  lines (largest: 224).
- Verified: `python -m unittest discover -s ralphman/loop/tests -t .`
  runs 75 tests, OK (same as before the split); the four new modules
  alone run 35 tests, OK.
- Removed `ralphman/loop/tests/test_engine.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`; guardrail tests pass.
