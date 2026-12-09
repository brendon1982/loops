# Goal: Audit SQLite connections — WAL mode everywhere

Recent work standardised hot SQLite paths on WAL (`PRAGMA
journal_mode=WAL`) plus `synchronous=NORMAL`. Audit every place the code
opens a SQLite connection and make sure the WAL convention is applied
consistently, so no code path silently runs in the default (rollback
journal) mode.

## What to do

1. **Inventory**: find every `sqlite3.connect(...)` call site across the
   repo (production code and tests): `ralphman/`, `ralph/`, `ralph2/`,
   `tools/`, and the test suites. For each, record whether the
   connection sets `journal_mode=WAL` (and, where the convention
   applies, `synchronous=NORMAL`).

2. **Apply the convention** where it belongs:
   - Production read/write paths that open board, chat, or goal
     databases should set WAL, matching the existing pattern in
     `ralphman/chats.py` and `ralphman/board.py`.
   - Read-only connections (e.g. the guarded query tool opening with a
     `mode=ro` URI) must NOT attempt to change journal mode — WAL is a
     property of the database file, set once by a writer; verify the
     read-only paths simply inherit it and leave a comment saying so.
   - Prefer a small shared helper (e.g. a `connect()` wrapper in the
     migrations registry or a new `ralphman/sqlite_conn.py`) over
     repeating pragmas at every call site, if the duplication is
     material; otherwise follow the existing per-module pattern.
   - Tests may keep plain connections where WAL adds nothing, but note
     the choice in a comment where a test deliberately skips it.

3. **Guard against regression**: add a test (or extend an existing one)
   that opens each production database path through the production code
   and asserts `PRAGMA journal_mode` returns `wal`.

## Constraints

- No behaviour change beyond the pragmas; no schema changes.
- Stdlib only.
- Keep the change small and reviewable: one commit's worth of work.

## Definition of done

- Every production `sqlite3.connect` call site either sets WAL (directly
  or via the shared helper) or is documented as read-only inheriting it.
- The regression test asserts WAL on the board, chat, and a goal
  database.
- All existing tests pass, plus the new one.