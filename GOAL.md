# Goal: SQLite migrations — schema-change helpers

Add small helper functions to the migrations utility (built in goal
001) that cover the schema changes we will actually write, so individual
migrations do not hand-roll SQLite's sharp edges.

## Problem

SQLite schema changes have sharp edges that every future migration will
hit:

- Adding a column with a default/backfill, dropping a column, renaming
  tables/columns are the common cases but each has gotchas.
- `ALTER TABLE ... DROP COLUMN` / `RENAME COLUMN` only exist in SQLite
  3.35+; the SQLite bundled with Python depends on the Python version
  (3.10 ships older). A table-rebuild approach works everywhere and
  avoids a compatibility matrix.
- Indexes will be needed eventually and there is currently no mechanism
  for them at all.

## Fix

Extend `ralphman/migrations.py` with helper functions that migrations
call. Each helper takes an open connection (inside the migration's
transaction) and does the right thing:

1. **`add_column(conn, table, column, definition)`** — add a column with
   a default, backfilling existing rows.
2. **`drop_column(conn, table, column)`** — drop a column via table
   rebuild (create new table without the column, copy data, drop old,
   rename), so it works on all supported SQLite versions.
3. **`rename_table(conn, old, new)`** and **`rename_column(conn, table,
   old, new)`** — use native `ALTER TABLE ... RENAME` where available,
   falling back to rebuild where not.
4. **`create_index(conn, name, table, columns, unique=False)`** —
   first-class index creation.
5. **`rebuild_table(conn, table, new_ddl, copy_sql)`** — the general
   table-rebuild primitive that the destructive helpers are built on,
   exposed for migrations that need it directly.

Design notes:

- Check `sqlite3.sqlite_version` if a helper wants to prefer native
  statements when available; the rebuild path must always work.
- Document in the module docstring that data backfills run inside the
  migration transaction and that large-table backfills should batch
  (irrelevant at current scale, but state the caveat).
- Keep the helpers small and boring; no autogeneration or diffing.

## Acceptance criteria

- All helpers exist in `ralphman/migrations.py` and are exercised by
  tests in `ralphman/tests/test_migrations.py`:
  - add column with default backfills existing rows;
  - drop column removes the column and preserves other data;
  - rename table and rename column update `sqlite_master` correctly;
  - create index produces the expected index (unique and non-unique);
  - rebuild_table copies data and preserves the primary key.
- Helpers work on the oldest SQLite version available in the test
  environment (no reliance on 3.35+ features).
- The full Python test suite passes (`ralphman/tests` and
  `test_ralph_feeder.py`).