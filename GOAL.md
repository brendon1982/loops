# Goal 20: Harden SQLite journal-mode pragmas against lock contention (test flake + production robustness)

## Background

`ralphman/tests/test_coordinator_api.py::test_stopped_coordinator_does_not_trigger_pipelines`
flakes intermittently with:

```
sqlite3.OperationalError: database is locked
```

raised from `tools/sqlite_conn.py` (`connect()`, the
`PRAGMA journal_mode=...` line) via `board.py::get_feature`.

Root cause (investigated and confirmed):

1. The test POSTs `/api/coordinator/start`, which starts the
   coordinator's housekeeping thread (`Coordinator._run` →
   `refresh_attention()` every `REFRESH_INTERVAL` = 2s), which reads
   and writes the test's temp `board.db`.
2. The test then calls `coordinator.run_pipeline(feature_id)`
   **inline on the main thread** while that housekeeping thread is
   concurrently touching the same database.
3. Every board connection re-executes `PRAGMA journal_mode=...`. A
   journal-mode *change* pragma needs an exclusive lock and can fail
   with `SQLITE_BUSY` immediately (it does not wait out the busy
   timeout the way ordinary statements do). The two threads race and
   the main thread's connection dies.

The parallel test sharding (`run_tests_parallel.py`) is NOT the
cause: each module gets its own temp dir via `paths.configure()`, so
no two sharded modules share a DB file. The 32-worker run only
widens the timing window (CPU contention → more thread
interleaving), which is why the flake surfaced after the parallel
refactor.

## What to do

### Fix A (test hygiene — zero production impact)

In `ralphman/tests/test_coordinator_api.py`,
`test_stopped_coordinator_does_not_trigger_pipelines`: ensure the
coordinator's housekeeping thread is not concurrently touching the
board DB while the test drives `run_pipeline()` inline. Options, in
preference order:

1. Stop the coordinator (or otherwise prevent the housekeeping
   thread from starting) before the inline `run_pipeline` call, and
   restart it for the part of the test that asserts the pending round
   runs after `/api/coordinator/start`.
2. Or make the test wait for / join any in-flight housekeeping pass
   before the inline call.

Keep the test's assertions unchanged: the rollup transition happens
while stopped, no pipeline run is triggered while stopped, and
starting the coordinator resumes the pending round to a `clean`
outcome with the feature `complete`.

### Fix B (production hardening — `tools/sqlite_conn.py`)

Make the `PRAGMA journal_mode=...` line in `connect()` best-effort,
mirroring the pattern that already exists in
`ralphman/migrations/registry.py::connect()` (which wraps the same
pragma in `try/except sqlite3.OperationalError` with a comment
explaining it is not fatal):

- Catch `sqlite3.OperationalError` around the journal-mode pragma
  only. If it fails, skip it and let the connection proceed.
- Do NOT guard `PRAGMA synchronous=NORMAL` — it is a per-connection
  setting that takes no locks and cannot fail with `SQLITE_BUSY`.
- Update the module docstring and the inline comment to document the
  new behaviour and the reasoning:
  - Journal mode is a durable property of the database file, not of
    the connection: once any writer switches the file to WAL, every
    later connection inherits it whether or not it re-issues the
    pragma. A failed pragma almost always means another connection
    holds the lock because it is writing — i.e. the file is already
    WAL.
  - Worst case (a legacy rollback-journal DB whose first writer hits
    a lock during the pragma): that connection continues in the old
    mode — writes still work, just with the slower per-commit fsync
    cost; the next uncontended connection flips the file to WAL.
    Transient perf blip, never a correctness issue.
  - The migration registry already treats this pragma as best-effort,
    so the "WAL enforced on every connection" guarantee was never
    actually held; this makes the two connection paths consistent.
- The success path must remain byte-for-byte identical: when the
  pragma succeeds, behaviour is unchanged.
- The `journal_mode` test-only seam (explicit value like `"OFF"`)
  keeps working exactly as before; the guard applies to it too.

### Explicitly out of scope

- Do NOT change the sharding in `run_tests_parallel.py` — the
  per-module temp-dir isolation is correct.
- Do NOT change `PipelineEventSink`'s `journal_mode` forwarding or
  any other coordinator behaviour (a follow-up may forward the test
  seam into the sink; keep this goal focused).
- Do NOT change busy timeouts, WAL settings, or synchronous levels.

## Verification

1. `python run_tests.py` — full suite green (53 Python modules +
   JS).
2. Repeat the previously flaky module several times to confirm the
   flake is gone, e.g.:
   `python -m unittest discover -s ralphman/tests -t ralphman/tests -p test_coordinator_api.py`
   run ~10 times, all passing.
3. `python run_tests_parallel.py` — full parallel run green.
4. Confirm the production success path is untouched: a quick manual
   check that the server still starts and the board DB is still in
   WAL mode after a normal run (`PRAGMA journal_mode;` on
   `ralphman/data/board.db` returns `wal`).

## Notes

- Keep the diff small: Fix A is test-only; Fix B is a ~5-line
  change plus docstring/comment updates in `tools/sqlite_conn.py`.
- Follow the repo's existing comment style (the migration registry's
  best-effort comment is the model to mirror).