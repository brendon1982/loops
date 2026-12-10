# Progress

## Goal: Document the parallel test runner in the README

- [x] Read the delivered implementation (`run_tests_parallel.py`): flags
  `-j/--jobs` (default `os.cpu_count()`), `-k/--filter` (repeatable),
  `--js`, `--list`; per-module subprocesses, captured output, PASS/FAIL
  summary table with wall time, non-zero exit on failure.
- [x] Verified flags via `--help` and `--list` (read-only invocations).
- [x] Updated README Tests section:
  - Added parallel invocation examples and a "Useful flags" block for
    `run_tests_parallel.py` alongside the sequential examples.
  - Documented the summary/failure output format and exit behavior.
  - Added guidance on when to use parallel vs sequential.
  - Added the missing `loop` row to the suite table (it exists in
    `run_tests.py` SUITES but was undocumented).
  - Added a note that the parallel runner shards per module (including
    `shared/tests/`) rather than per suite.
- [x] Self-check: every documented command/flag exists in the delivered
  code; no code changes outside documentation.

Status: complete.