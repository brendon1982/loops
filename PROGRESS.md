# Progress

## Goal 001: SQLite migrations core — DONE

### What was built

- `ralphman/migrations.py` (stdlib only):
  - `Migration` — version (int >= 1), description, callable(conn);
    `@migration(version, description)` decorator.
  - `Schema(name, migrations)` — sorted by version, duplicates rejected;
    `current_version(conn)` reads `PRAGMA user_version`;
    `migrate(conn)` applies all pending migrations in order.
  - `SchemaRegistry` + default `registry` with `register()` /
    `get_schema()` helpers.
  - `connect(path, timeout=30)` — autocommit connection with busy
    timeout for `BEGIN IMMEDIATE` racing.
  - Errors: `AheadOfCodeError` (db newer than code, loud failure, no
    rollbacks), `MigrationFailure` (names failing migration, states db
    is intact at previous version).
- Correctness properties implemented:
  - Atomicity per migration: migration + `user_version` bump in one
    `BEGIN IMMEDIATE` transaction; rollback on failure.
  - `BEGIN IMMEDIATE` with connect timeout (server/feeder race ->
    winner + waiter).
  - Ahead-of-code detection.
  - Idempotent `migrate()` (no-op when current).
  - Fresh databases run all migrations from 0 (no snapshot).
  - Linear, forward-only, append-only.
- `ralphman/tests/test_migrations.py` — 15 tests covering: empty db ->
  latest; step-up per version; migrate twice no-op; ahead-of-code error;
  failing migration leaves `user_version` + schema unchanged (atomicity);
  fresh-build equals step-up (`sqlite_master` dump comparison); plus
  validation, non-consecutive versions, registry roundtrip.

### Verification

- `python -m unittest ralphman.tests.test_migrations` — 15 tests OK.
- `python -m unittest discover -s ralphman/tests -p "test_*.py"` —
  173 tests OK.
- `python -m unittest test_ralph_feeder` — 27 tests OK.
- `chats.py` untouched (git status shows only new files).

### Notes for next iterations

- Goal 002: schema-change helpers; goal 003: convert `chats.py`
  `CREATE TABLE IF NOT EXISTS` statements to migrations registered in
  the default registry.
- `Schema.migrate()` takes any open connection; use
  `migrations.connect()` for the timeout/autocommit behaviour.