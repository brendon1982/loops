# Progress

## Goal: SQLite migrations — schema-change helpers

Status: COMPLETE

### Done

- Added schema-change helpers to `ralphman/migrations.py`:
  - `add_column(conn, table, column, definition)` — ALTER TABLE ADD COLUMN
    with default backfill (SQLite backfills existing rows automatically).
  - `drop_column(conn, table, column)` — table-rebuild path (no reliance on
    SQLite 3.35+ DROP COLUMN); reconstructs column defs from PRAGMA
    table_info.
  - `rename_table(conn, old, new)` — native `ALTER TABLE ... RENAME TO`
    (available in all supported versions).
  - `rename_column(conn, table, old, new)` — native `RENAME COLUMN` when
    `sqlite3.sqlite_version >= 3.25`, otherwise rebuild fallback (fallback
    path tested by monkeypatching the version check).
  - `create_index(conn, name, table, columns, unique=False)` — accepts a
    string or list of columns.
  - `rebuild_table(conn, table, new_ddl, copy_sql)` — general rebuild
    primitive (create `_rebuild_<table>`, copy, drop old, rename).
  - Module docstring documents that helpers run inside the migration
    transaction and that large-table backfills should be batched.
- Added `SchemaChangeHelperTests` in `ralphman/tests/test_migrations.py`
  covering: add column backfill (with and without default), drop column
  (data + PK preserved, missing column raises), rename table/column
  (sqlite_master updated, fallback rebuild path, no leftover rebuild
  tables), create index (unique rejects duplicates, non-unique allows,
  empty columns raises), rebuild_table (data copy, PK preserved), and
  helper failure rolling back inside a migration transaction.

### Verification

- `python -m unittest ralphman.tests.test_migrations` — 30 tests OK
- `python -m unittest discover -s ralphman/tests -p "test_*.py"` — 188 tests OK
- `python -m unittest test_ralph_feeder` — 27 tests OK