# Progress — Goal 20: SQLite journal-mode pragma hardening

## Status: COMPLETE (iteration 2)

Both fixes implemented and fully verified.

### Fix B — `tools/sqlite_conn.py`

- Wrapped only the `PRAGMA journal_mode=%s` line in `connect()` in
  `try/except sqlite3.OperationalError: pass`; `PRAGMA synchronous=NORMAL`
  stays outside the guard (per-connection, takes no locks).
- Updated the module docstring (`mode="writer"` section) and the inline
  comment with the goal's reasoning: journal mode is a durable file
  property; a failed pragma means another writer holds the lock (file is
  already WAL); worst case is a transient perf blip on a legacy
  rollback-journal DB; the migration registry already treats this pragma
  as best-effort, so this makes the two connection paths consistent.
- Success path unchanged; the `journal_mode` test seam (`"OFF"`) still
  works and is guarded the same way.

### Fix A — `ralphman/tests/test_coordinator_api.py`

In `test_stopped_coordinator_does_not_trigger_pipelines`, after the
`POST /api/coordinator/start` 200 assertion and before the inline
`run_pipeline` call: `paths.coordinator.stop()` (joins the housekeeping
thread, so no `refresh_attention` pass is in flight) followed by
`paths.coordinator.start()` (so `tearDown`'s `stop()` still exercises
the normal running path). All test assertions unchanged.

### Verification (all run this iteration)

1. `python -m unittest discover -s ralphman/tests -t ralphman/tests -p
   test_coordinator_api.py` — run 10 times, all OK.
2. `python run_tests.py` — exit 0; all 53 Python modules PASS + 11/11
   JS test files.
3. `python run_tests_parallel.py` — exit 0; total PASS, 0 FAIL lines,
   wall time 8.44s.
4. Production success path: `PRAGMA journal_mode;` on
   `ralphman/data/board.db` returns `wal`.
5. Manual checks of the new guard:
   - writer connection still sets WAL; reader inherits it;
   - `journal_mode="OFF"` seam still yields `delete` mode;
   - with an external `BEGIN EXCLUSIVE` lock held, `connect()` survives
     the SQLITE_BUSY on the pragma (guard works) and the DB remains
     readable.
6. `tools/test_sqlite_conn.py` — 14 tests OK.
