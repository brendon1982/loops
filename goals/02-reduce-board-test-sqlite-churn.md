# Goal: Cut SQLite connection churn in the ralphman board tests

`ralphman/tests/test_board.py` takes ~15.5 seconds for 142 tests, and
profiling shows the cost is almost entirely SQLite connection lifecycle
work on throwaway databases. Reduce that overhead without weakening
what the tests assert.

## Context — the problem

Profile of `test_board.py` (see `investigations/profile_board.py`):

- 1,807 `sqlite3.Connection.close()` calls costing ~5.4s total (~3ms
  each). Closing the last connection to a WAL database triggers a
  checkpoint and deletion of the `-wal`/`-shm` files; on Windows this
  is the single biggest line item.
- 297 `registry.connect()` calls (migrations) costing ~3.4s (~11ms
  each: `sqlite3.connect` + `PRAGMA journal_mode=WAL`, which needs an
  exclusive lock and rewrites the journal mode on a fresh file).
- 1,481 `commit()` calls costing ~2.6s.
- `BoardStore.__init__` runs a full board migration + FTS bootstrap +
  loop-config seed per test (150 constructions).
- `create_card` **eagerly creates and migrates a separate goal SQLite
  database per card** (`ralphman/board.py` ~lines 313-329): 149 cards
  across the suite = 149 extra database files, each with its own
  migration transaction. Most card-creating tests never touch the goal
  DB.

The tests themselves are reasonable (~1 card per test; link/cycle tests
legitimately need 3). The waste is in the per-test infrastructure cost,
not the test logic.

Note: a previous change already moved the temp-dir creation to
`setUpClass` (one `mkdtemp`/`rmtree` per test class, fresh subdirectory
per test). That saved ~0.15s — the dir churn was never the bottleneck.
Keep that structure; it is parallelism-safe.

## What to build

Pick the approach(s) that measure best; each must keep per-test
isolation (fresh board state per test) and stay process-parallel-safe
(the parallel runner goal shards by module, but tests within a module
must not depend on shared mutable state):

1. **Pre-migrated template database**: build one migrated `board.db`
   (and optionally one migrated goal-DB template) once per test class
   in `setUpClass`, and have each test copy the template file(s) into
   its own subdirectory instead of migrating from scratch. `Schema.migrate`
   is a no-op on an already-current database, so `BoardStore.__init__`
   stays cheap. Verify the FTS bootstrap and loop-config seed still
   behave (they are idempotent checks, but measure).
2. **Cheaper throwaway connections for tests**: investigate whether the
   test-only databases can skip WAL (e.g. `journal_mode=MEMORY` or
   `journal_mode=OFF` via a test seam) to avoid the close-time
   checkpoint tax. This must be a *test-side* seam — production code
   keeps WAL + synchronous=NORMAL exactly as today. If no clean seam
   exists, adding a narrowly-scoped, documented one to
   `tools/sqlite_conn.py` or `ralphman/migrations/registry.py` is
   acceptable, but it must not change production behaviour.
3. **Lazy goal-DB creation (optional, only if clean)**: if the engine
   and board API can tolerate it, allow goal-DB creation to be deferred
   (created on first access) behind an explicit flag used by tests.
   Production behaviour (eager creation) must not change. Only do this
   if it does not complicate `board.py`'s invariants.

## Constraints

- No test may lose isolation or change its assertions.
- Production behaviour (WAL, eager goal DBs, migration semantics) must
  not change.
- Keep the `setUpClass` temp-dir structure from the previous change.
- Measure before and after with `investigations/time_ralphman_modules.py`
  (or equivalent) and record the numbers in PROGRESS.md.

## Tests

- All 142 `test_board.py` tests must pass unchanged (assertions
  untouched).
- Any new seam (template DB helper, journal-mode flag) needs its own
  unit tests proving production defaults are unaffected.

## Acceptance criteria

- `test_board.py` wall time drops materially (target: under ~8s, i.e.
  roughly halved) with all tests still passing.
- The full `ralphman` suite shows the corresponding improvement.
- No production code path changes behaviour; any new seam is
  test-only and documented.
