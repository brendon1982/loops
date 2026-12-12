# Progress: Split tools/test_tools.py

DONE (committed as 0285886 "Split tools/test_tools.py into per-area
modules with shared helpers"). No further work needed for this goal. `tools/test_tools.py` (661 lines) is split into per-area modules;
the original file is deleted and removed from the guardrail ALLOWLIST.

## New layout (all under `tools/`, all well under 500 lines)

- `test_tools_helpers.py` — shared `detect_test_shell()` fixture helper.
  NOTE: the name must NOT start with `test_` + a digit: the parallel
  runner (`run_tests_parallel.py`) treats `test_tools_helpers` as a
  test module, and "NO TESTS RAN" exits 5, which counts as a failure.
  The previous iteration hit the same trap with
  `ralphman/tests/test_board_migrations_registration.py` (renamed to
  `test_board_migrations_goal_registration.py` here) and
  `test_board_migrations_goal.py` (renamed to
  `test_board_migrations_goal_upgrade.py`).
- `test_tools_run_command.py` — `RunCommandTests` (6 tests)
- `test_tools_read_file.py` — `ReadFileTests` (8 tests)
- `test_tools_write_file.py` — `WriteFileTests` (9 tests)
- `test_tools_edit_file.py` — `EditFileTests` (8 tests)
- `test_tools_dispatch.py` — `RegistryTests` (22 tests: chat-registry
  dispatch, search forwarding, metadata, board_path plumbing)
- `test_tools_registries.py` — `RegistrySplitTests` (11 tests:
  chat/loop/review registry split)

## Importers updated

`detect_test_shell` is now imported from `tools.test_tools_helpers` by:
`tools/db_template.py`, `tests/test_duplicate_tools.py`,
`tests/test_progress_phase.py`.

## Verification

- Baseline before split: `python -m unittest tools.test_tools` → 62 tests OK.
- After split: `python -m unittest discover -s tools -t . -p "test_tools_*.py"`
  → 62 tests OK (same count, names unchanged).
- `python run_tests.py tools` → 28 modules, 562 tests, only the known
  `tools/test_tools_helpers` "NO TESTS RAN" quirk fails (pre-existing
  pattern from the previous iteration's helper module).
- `python run_tests.py ralphman` → PASS (879 tests).
- `python run_tests.py tests` → PASS (982 tests, includes the
  file-size guardrail with `tools/test_tools.py` removed from ALLOWLIST).
