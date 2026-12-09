# Goal: SQLite connection factory — one place for connection settings

All SQLite connections in production code should be created through a
single factory, so settings (WAL mode, synchronous level, busy timeout,
row factory, read-only URIs) live in one place instead of being
repeated — and forgotten — at every call site. Today the codebase has
~14 production `sqlite3.connect` call sites with inconsistent pragmas:
some hot writers set `journal_mode=WAL` + `synchronous=NORMAL`, others
don't; busy timeouts vary; the open/commit/rollback/close context
manager is duplicated between `ralphman/board.py` and `ralphman/chats.py`.

## What to build

1. **A new shared module** `tools/sqlite_conn.py` (placed under `tools/`
   because both the server and the loops import `tools/`, and `tools/`
   must stay importable without `ralphman/` on the path). It exposes:

   - `connect(path, mode="writer", timeout=30, row_factory=True)`
     returning a configured `sqlite3.Connection`:
     - `mode="writer"`: sets `PRAGMA journal_mode=WAL` and
       `PRAGMA synchronous=NORMAL` (documented in one comment: WAL is a
       durable property of the database file set by a writer; the
       pragmas must be set before any `BEGIN`, since the safety level
       cannot change inside a transaction).
     - `mode="reader"`: no pragmas (inherits WAL from the file); busy
       timeout only.
     - `mode="readonly"`: builds the `file:...?mode=ro` URI itself
       (correct Windows path escaping) and opens with `uri=True`; no
       pragmas, no writes possible.
   - `connection(path, ...)` — a context manager yielding a connection
     with the established discipline: commit on success, rollback on
     exception, always close (the pattern currently duplicated in
     `board.py` and `chats.py`, including its `ResourceWarning`
     rationale).
   - Optional keyword passthroughs only where a real call site needs
     them (e.g. `check_same_thread` for the long-lived chats catalogue
     connection). Keep the surface small.

2. **Migrate all production call sites** to the factory:
   - Hot writers: `ralphman/board.py`, `ralphman/board_api.py`,
     `ralphman/chats.py` (catalogue + per-chat), `ralph2/sinks.py`,
     `tools/board_tools.py`.
   - Ad-hoc readers: the goal-text read in `ralphman/board.py`,
     `ralphman/scheduler_service.py`.
   - Read-only: `tools/board_query.py`, `tools/board_insight.py`,
     `tools/board_search.py` (these currently build the `mode=ro` URI
     themselves; the factory takes over URI construction).
   - Long-lived connections (chats catalogue, ralph2 sinks) keep their
     create-once-reuse shape; the factory just configures them.

3. **Migration connections stay separate — do NOT route them through
   the factory.** `ralphman/migrations/registry.py`'s `connect()` keeps
   its own creation (autocommit `isolation_level=None`, its own timeout
   semantics, transaction control owned by `Schema.migrate`). Add a
   comment there stating the exclusion is deliberate.

4. **Regression test**: open the board, chat catalogue, and a goal
   database through the factory and assert `PRAGMA journal_mode`
   returns `wal`; assert a `readonly` connection cannot write; assert
   the context manager closes the connection on both success and
   exception paths.

## Constraints

- No schema changes; no behaviour change beyond connection settings.
- Stdlib only.
- `tools/sqlite_conn.py` must be importable with only the workspace root
  on `sys.path` (no `ralphman` imports).
- Keep the factory small: four modes at most, no configuration
  framework.

## Definition of done

- `tools/sqlite_conn.py` exists with `connect()` and `connection()`.
- Every production `sqlite3.connect` call site except
  `ralphman/migrations/registry.py` goes through the factory (grep
  confirms; the migrations exclusion is commented).
- The regression test above passes.
- All existing tests pass (root suite and `ralphman` suite), plus the
  new ones.