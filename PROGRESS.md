# Goal: Cut SQLite connection churn in ralphman board tests

## Status: COMPLETE — all acceptance criteria met and verified

## What was done (across both iterations)

1. **Journal-mode test seam** (default `None` = production WAL, unchanged):
   - `tools/sqlite_conn.py`: `connect()`/`connection()` gained a
     keyword-only `journal_mode=None` param; writer mode executes
     `PRAGMA journal_mode=<journal_mode or "WAL">`. Documented in the
     module docstring as a test-only seam.
   - `ralphman/migrations/registry.py::connect()`: same `journal_mode=None`
     param, same best-effort pragma pattern.
   - `ralphman/board.py::BoardStore.__init__`: new keyword-only
     `journal_mode=None` stored on the instance; `_board()`,
     `_migrate_board()`, and `_migrate_goal_db()` pass it through.
     Production call sites never pass it → WAL everywhere, unchanged.
2. **Pre-migrated template board DB in `test_board.py`**: each of the four
   test classes builds one migrated template (`template.db`, built with
   `journal_mode="OFF"`) in `setUpClass`; each test's `setUp` copies the
   template into its fresh subdir and constructs
   `BoardStore(..., journal_mode="OFF")`. The `setUpClass` temp-dir
   structure from the previous change is kept.
3. **LoopConfigSeedTest fix**: the template carries a seeded
   `loop_config` row, so the seeding tests (which need a board with no
   row, or a specific row) now call a new `_delete_prompt_row()` helper
   first. Assertions untouched — only the pre-condition setup changed.
   Lazy goal-DB creation (GOAL.md option 3) was deliberately skipped:
   several tests assert the goal file exists right after `create_card`.
4. **Unit tests for the new seams** (added this iteration):
   - `tools/test_sqlite_conn.py` → `JournalModeSeamTest`:
     `journal_mode="OFF"` yields `off` and no `-wal`/`-shm` sidecars;
     default (no argument) still yields `wal`; `connection()` context
     manager forwards `journal_mode`.
   - `ralphman/tests/test_migrations.py` → two new tests in
     `MigrateTests`: `registry.connect(path)` defaults to `wal`;
     `registry.connect(path, journal_mode="OFF")` yields `off` with no
     sidecar files.
   - `ralphman/tests/test_board.py` → `JournalModeSeamTest`:
     `BoardStore(path)` (no flag) produces a WAL board DB;
     `BoardStore(path, journal_mode="OFF")` produces a non-WAL one
     (after close, a non-WAL file reports `delete`, so the assertion is
     "not wal" + no `-wal`/`-shm` sidecars).

## Measurements (actually run)

- Baseline before changes: `python -m unittest ralphman.tests.test_board`
  → **142 tests, 15.8s, OK**.
- After the optimisation: `python -m unittest ralphman.tests.test_board`
  → **142 tests, 2.9s, OK** (target was <8s).
- After adding the seam tests: `python -m unittest tools.test_sqlite_conn
  ralphman.tests.test_migrations ralphman.tests.test_board`
  → **193 tests, 3.9s, OK** (test_board now 144 tests).
- Full ralphman suite via `python investigations/time_ralphman_modules.py`
  → **all 21 modules OK, TOTAL 42.57s** (test_board 3.01s / 144 tests).
- Board-adjacent suites that construct `BoardStore` with production
  defaults, confirming no behaviour change:
  - `ralphman.tests.test_board_api` + `test_board_sse` +
    `test_board_migrations`: 65 tests, OK.
  - `tools.test_board_tools`: 40 tests, OK.

## Acceptance criteria check

- ✅ `test_board.py` wall time: 15.8s → ~3.0s (target <8s), all tests pass.
- ✅ Full ralphman suite: all modules OK (42.57s total, parallel).
- ✅ No production code path changes behaviour: the `journal_mode`
  parameter defaults to `None` (= WAL) everywhere and no production call
  site passes it; the seam is documented as test-only in
  `tools/sqlite_conn.py`, `registry.py`, and `board.py`.
- ✅ New seams have their own unit tests proving production defaults are
  unaffected (see item 4 above).