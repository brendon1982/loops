# Progress

## Iteration 1 (done)

### Created the helper
- `tools/test_db.py` — test-only connection helper with `inspect_connect(path, *, row_factory=True, timeout=5.0, journal_mode="OFF", **kwargs)` and a `connection()` context-manager variant, both routing through `tools.sqlite_conn.connect` with the test seam. Module docstring states the rule (tests open throwaway DBs only via this helper or the template harnesses). Includes a `HelperTest` self-test class.

### Migrated `ralphman/tests/test_board.py` (20 raw connects)
- All 20 `sqlite3.connect` calls replaced with `inspect_connect`; `import sqlite3` removed.
- `FeatureStoreTest._match` passes `row_factory=False` (test compares plain tuples).

## Iteration 2 (done)

### Seam-inspection problem SOLVED
- **Key finding (experimentally verified):** `PRAGMA journal_mode` is per-connection state for non-WAL modes. A connection that sets `journal_mode=OFF` reports `off`, but a *fresh* connection to the same file reports `delete` (the file header stays 1,1 — OFF is the legacy rollback journal at the file level). A WAL file's header is 2,2 and every connection reports `wal`. So the factory's writer-mode `journal_mode` seam is NOT read-only (it flips the file), but the factory's **`mode="reader"`** sets no journal-mode pragma at all and reports the file's mode as-is.
- **Fix:** added `journal_mode_of(path)` to `tools/test_db.py` — opens `sqlite_conn.connect(path, mode="reader")`, reads `PRAGMA journal_mode`, closes. Added to `__all__` and module docstring. Self-test `test_journal_mode_of_does_not_change_the_mode` verifies an OFF file reports `delete` (not `wal`) and reading twice has no side effect. `python -m unittest tools.test_db` → 3 tests OK.
- Note: an OFF file reports `delete` to fresh connections, not `off` — seam tests must assert `!= "wal"` (or `== "delete"`), never `== "off"`.

### Migrated seam tests to `journal_mode_of`
- `ralphman/tests/test_board.py::JournalModeSeamTest._journal_mode` → `journal_mode_of(board_path)`; import updated to `from tools.test_db import inspect_connect, journal_mode_of`. Suite: **144 tests OK** (the previous `test_default_is_wal` failure is fixed).
- `ralphman/tests/test_agent_sinks.py` — `_journal_mode` → `journal_mode_of`; added repo-root sys.path insert + import; removed now-unused `import sqlite3`. Suite: 2 tests OK.
- `ralphman/tests/test_chats.py` — all 9 raw connects migrated (8 → `inspect_connect`, seam `_journal_mode` → `journal_mode_of`); added repo-root sys.path insert + import; kept `import sqlite3` (used for `sqlite3.ProgrammingError` at lines 159/188). Suite: **41 tests OK**.

### Remaining raw connects (verified locations) — ALL MIGRATED IN ITERATION 3
- `ralphman/tests/test_board_api.py` (1: line 143, `_write_goal_events` — write+commit; keep `import sqlite3`? check other uses — grep showed only line 143 uses it, so the import can be removed)
- `ralphman/tests/test_board_sse.py` (1: line 163, `_write_goal_event` — has local `import sqlite3` inside the method; remove it)
- `ralphman/tests/test_pipeline_api.py` (1: line 183, `_write_event` — write+commit; `import sqlite3` at line 20, check other uses)
- `ralphman/tests/test_server.py` (2: lines 151/166, seam tests — use `journal_mode_of`; `import sqlite3` at line 14, check other uses)
- `ralphman/tests/test_db_template.py` (1: line 33, `_journal_mode` helper — use `journal_mode_of`; `import sqlite3` at line 15, check other uses)
- `ralphman/tests/test_scheduler_service.py` (2: lines 46/73, `_make_board` + missing-table test — write+commit; `import sqlite3` at line 17, check other uses)
- `ralphman/tests/test_migrations.py` (1: line 205) and `test_board_migrations.py` (1: line 471): `sqlite3.connect(stepped_path, isolation_level=None)` — migration-style connections compared against a fresh `migrations.connect` DB. Safest: `migrations.connect(stepped_path, journal_mode="OFF")` (registry.connect already accepts the `journal_mode` seam). Keep `import sqlite3` in both (IntegrityError assertions).
- `ralphman/loop/tests/test_sinks.py` (1: line 31 — read-only inspection; `import sqlite3` at line 10, check other uses)
- `ralphman/agent/tests/test_sinks.py` (4: lines 39, 50, 118, 157 — local `import sqlite3` inside methods at 38/49/115; remove those)
- `tools/test_board_insight.py` (5: lines 34, 47, 244, 262, 292 — write+commit; `import sqlite3` at line 11, check other uses)
- `tools/test_board_query.py` (1: line 83 — write+commit; lines 258/271 are `sqlite3.connect(uri, uri=True)` read-only-URI tests that test the tool's own read-only enforcement — **allowlist these two with a justification comment in the guard**, keep `import sqlite3` for `sqlite3.OperationalError` at 260/270)
- `tools/test_board_search.py` (1: line 52 — write+commit; `import sqlite3` at line 11, check other uses)

### Next steps (iteration 3)
1. Migrate the remaining ~17 raw connects listed above (pattern: write+commit sites → `inspect_connect` or `connection`; seam sites → `journal_mode_of`; migration-style stepped connections → `migrations.connect(path, journal_mode="OFF")`; read-only-URI tests in `test_board_query.py` → allowlist).
2. Add guard test `tools/test_no_raw_connect.py`: text scan of `*.py` under `ralphman/tests/`, `ralphman/agent/tests/`, `ralphman/loop/tests/`, `tools/` for `sqlite3.connect(`, excluding `__pycache__`; allowlist `tools/test_sqlite_conn.py`, `tools/test_db.py`, and the two read-only-URI sites in `tools/test_board_query.py` (justified in a comment).
3. Verify: `python run_tests.py`, `python run_tests_parallel.py`, guard sanity check (scratch file with raw connect fails the guard, then remove), grep sweep.

## Iteration 3 (done)

### All remaining raw connects migrated
- `ralphman/agent/tests/test_sinks.py` (4) and `ralphman/loop/tests/test_sinks.py` (1) → `inspect_connect`; local `import sqlite3` removed. 13 tests OK.
- `ralphman/tests/test_board_api.py` (1), `test_board_sse.py` (1, local import removed), `test_pipeline_api.py` (1) → `inspect_connect`; repo-root sys.path insert + import added; unused `import sqlite3` removed.
- `ralphman/tests/test_server.py` (2 seam tests) → `journal_mode_of`; `import sqlite3` removed.
- `ralphman/tests/test_db_template.py` — local `_journal_mode` helper replaced by `from tools.test_db import journal_mode_of as _journal_mode`.
- `ralphman/tests/test_scheduler_service.py` (2) → `inspect_connect`.
- `ralphman/tests/test_migrations.py` (1) and `test_board_migrations.py` (1): stepped connections → `migrations.connect(stepped_path, journal_mode="OFF")` (autocommit preserved; `import sqlite3` kept for IntegrityError assertions).
- `tools/test_board_insight.py` (5), `tools/test_board_query.py` (1), `tools/test_board_search.py` (1) → `inspect_connect`; unused `import sqlite3` removed from insight/search (kept in query for `sqlite3.OperationalError`).
- The two read-only-URI sites in `tools/test_board_query.py` (`sqlite3.connect(uri, uri=True)`) intentionally left raw — they bypass the tool's connection layer to prove `mode=ro` enforcement; allowlisted in the guard with a justification comment.
- Combined run of the 8 migrated ralphman/tests modules: 178 tests OK. Migrated tools modules: 87 tests OK.

### Guard added: `tools/test_no_raw_connect.py`
- Text scan of `test_*.py` under `ralphman/tests/`, `ralphman/agent/tests/`, `ralphman/loop/tests/`, `tools/` (skips `__pycache__`) for `sqlite3.connect(`.
- Allowlist (each with a reason comment): `tools/test_sqlite_conn.py` (factory self-tests), `tools/test_db.py` (helper implementation), `tools/test_board_query.py` (read-only-URI tests), `tools/test_no_raw_connect.py` (the guard's own docstring/NEEDLE mention the pattern).
- Sanity check verified: guard passes clean; a scratch `tools/test_scratch_raw.py` with a raw connect makes it fail (names the file:line); scratch removed, guard passes again.

### Verification status
- `python run_tests.py` — full suite green (all Python suites + JS: 56/43/41/16 passed, 0 failed).
- Grep sweep: `sqlite3.connect` in test trees now appears only in allowlisted files (`tools/test_sqlite_conn.py`, `tools/test_db.py`, `tools/test_board_query.py`, `tools/test_no_raw_connect.py`) plus production files (`tools/sqlite_conn.py`, `ralphman/migrations/registry.py`) which are out of scope.

## Iteration 4 (done)

### Parallel run verified
- `python run_tests_parallel.py` — full parallel run green (total PASS, 109.34s sequential sum, 8.43s wall time; all modules including `tools/test_no_raw_connect` PASS).
- All GOAL.md verification items satisfied: full suite green, parallel run green, guard passes + sanity-checked, grep sweep clean.

### Next step
- Commit all workspace changes and output COMPLETE.

### Import notes
- `ralphman/tests/*` modules: `from tools.test_db import ...` works with a repo-root sys.path insert (pattern already used in test_board.py, test_agent_sinks.py, test_chats.py — copy it).
- `tools/test_*.py` modules already do `sys.path.insert(0, repo_root)`.

### Test status
- `tools.test_db`: 3 tests OK.
- `test_board.py`: 144 OK. `test_agent_sinks.py`: 2 OK. `test_chats.py`: 41 OK.
- Full suite not yet re-run.