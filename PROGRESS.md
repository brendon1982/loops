# Progress: Split ralphman/tests/test_board_migrations.py

## Done this iteration

- Inventoried the 699-line `test_board_migrations.py` (20 tests, 3 classes).
- Created shared helper `ralphman/tests/board_migrations_helpers.py`
  (sys.path setup, `_user_version`/`_tables`/`_columns`/`_indexes` helpers,
  and `BoardMigrationsTestCase` with temp-dir lifecycle; subclasses set
  `tmp_prefix`/`db_name`).
- Split the tests into four modules (test names unchanged):
  - `test_board_migrations_registration.py` (44 lines, 3 tests)
  - `test_board_migrations_upgrade.py` (323 lines, 9 tests: fresh DB +
    step-ups v2–v8)
  - `test_board_migrations_upgrade_late.py` (263 lines, 5 tests: step-ups
    v10–v12, migrate-twice noop, fresh==step-up)
  - `test_board_migrations_goal.py` (102 lines, 4 tests)
- Deleted the original `test_board_migrations.py`.
- Removed `ralphman/tests/test_board_migrations.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`; that guardrail test now passes.
- Verified: `python -m unittest discover -s tests -t tests
  -p "test_board_migrations_*.py"` from `ralphman/` ran 20 tests OK before
  the final file split; guardrail suite passes.

## Notes

- The helper's sys.path setup inserts both `ralphman/tests/../..` (repo
  root, for `from ralphman import ...`) and `ralphman/tests/..` so the
  module imports work under both discovery modes.
- Pre-existing, unrelated flakiness: `test_coordinator_recovery.py`
  failures occur on the pristine tree too (verified via git stash), so
  they are not caused by this refactor.

## Final verification (this iteration)

- Re-ran the split modules: `python -m unittest discover -s tests -t tests
  -p "test_board_migrations_*.py"` from `ralphman/` — **20 tests, OK**.
- Guardrail suite passes (`tests.test_file_size_guardrail`, 2 tests OK).
- All new files are under 500 lines (max: 323).
- Committed all changes. Goal complete.