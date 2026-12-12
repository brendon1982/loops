# PROGRESS

## Split ralphman/agent/tests/test_runner.py — DONE

The 529-line `test_runner.py` was split into per-area modules (25 tests,
unchanged names/assertions; all pass):

- `runner_test_base.py` — shared `RunnerTestBase`, `GOAL`, `INSTRUCTIONS`
  (mirrors `ralphman/loop/tests/engine_test_base.py`).
- `test_runner_lifecycle.py` — `TestDefaultChat`, `TestCompletion`,
  `TestEventSequence` (147 lines).
- `test_runner_caps.py` — `TestCaps`, `TestCancellation` (116 lines).
- `test_runner_errors.py` — `TestErrorPaths` (135 lines).
- `test_runner_tokens.py` — `TestUsageInModelMessage`,
  `TestResultTokenTotals` (195 lines).

Original file deleted. `ralphman/agent/tests/test_runner.py` removed from
the ALLOWLIST in `tests/test_file_size_guardrail.py`.

Verification:
- `python -m unittest discover -s ralphman/agent/tests -t . -p "test_runner_*.py"`
  → Ran 25 tests, OK (same count as before the split).
- Full agent tests dir → Ran 31 tests, OK.
- `tests.test_file_size_guardrail` → OK.
