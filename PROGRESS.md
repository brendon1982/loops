# Progress

## Goal: Split ralphman/tests/test_migrations.py — COMPLETE

Split the 554-line `ralphman/tests/test_migrations.py` into per-area
modules (pure refactor; all 35 tests preserved, names unchanged):

- `ralphman/tests/_migrations_test_helpers.py` (56 lines) — shared
  builders/dump utilities (`_schema_with_three_migrations`,
  `_schema_with_failing_migration`, `_dump`, `_user_version`).
- `ralphman/tests/test_migrations_registry.py` (74 lines) —
  `MigrationTests` + `RegistryTests` (7 tests).
- `ralphman/tests/test_migrations_upgrade.py` (211 lines) —
  `MigrateTests`: migrate/step-up/atomicity/connect seams (10 tests).
- `ralphman/tests/test_migrations_helpers.py` (212 lines) —
  `SchemaChangeHelperTests` (15 tests).
- `ralphman/tests/test_migrations_package_surface.py` (98 lines) —
  `PackageSurfaceTests` (3 tests).

Original file deleted. Removed `ralphman/tests/test_migrations.py`
from the ALLOWLIST in `tests/test_file_size_guardrail.py`. Updated the
stale doc reference in `ralphman/migrations/core.py`.

Verification:
- Baseline before split: 35 tests OK. After split: 35 tests OK
  (7+10+15+3), run via the same discovery command the parallel runner
  uses (`unittest discover -s ralphman/tests -t ralphman/tests`).
- `tests.test_file_size_guardrail`: OK.
- `test_board_migrations*` suites: 20 tests OK.
- `test_run_tests_parallel` has 2 pre-existing failures (verified via
  `git stash` on the untouched tree: one hardcodes the old
  `ralphman/tests/test_migrations` label, one expects a `RESULT: FAIL`
  string the runner now prints as `VERDICT: FAIL`). Not caused by this
  refactor; left untouched.
