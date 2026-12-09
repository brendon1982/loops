# Progress

## Iteration 1 (done)

Created `tools/sqlite_conn.py` with `connect(path, mode="writer", timeout=30,
row_factory=True, **kwargs)` and the `connection()` context manager (commit on
success, rollback on exception, always close). Modes: `writer` (WAL +
synchronous=NORMAL pragmas, documented), `reader` (no pragmas), `readonly`
(builds `file:...?mode=ro` URI via `pathlib.Path.as_uri()` for correct Windows
escaping, opens with `uri=True`). Stdlib only, no ralphman imports.

Migrated production call sites to the factory:

- `ralphman/board.py` — `_read_goal_row` (reader mode) and `_board()` context
  manager (delegates to `sqlite_conn.connection`; removed `_connect_board`).
- `ralphman/chats.py` — `_connect_catalogue` and `_connect_chat` (writer mode,
  `check_same_thread=False` passthrough).
- `ralphman/board_api.py` — `_connect_goal_db` (writer mode).
- `ralphman/scheduler_service.py` — goal-text read (reader mode).
- `ralph2/sinks.py` — `_write` (writer), `events`/`iterations` (reader).
- `tools/board_tools.py` — `_connect_goal_db` (writer).
- `tools/board_query.py`, `tools/board_insight.py`, `tools/board_search.py` —
  readonly helpers now delegate to the factory (URI construction removed).

Import strategy for `tools.sqlite_conn` in ralphman modules: try
`from tools import sqlite_conn`, on ImportError insert the workspace root
(parent of ralphman/) into `sys.path` and retry (server runs with ralphman/
itself on sys.path). Same pattern used in board.py, chats.py, board_api.py.

## Iteration 2 (done)

1. **`ralph2/sinks.py` import fallback** — added the same try/except
   sys.path fallback around `from tools import sqlite_conn` (added `os` and
   `sys` imports). Verified: with only `ralphman/` on sys.path,
   `import ralph2.sinks` resolves `tools.sqlite_conn` to the workspace-root
   module.
2. **Deliberate-exclusion comment** — added to `ralphman/migrations/registry.py`
   `connect()` docstring: migration connections are intentionally NOT routed
   through the factory (autocommit `isolation_level=None`, own timeout
   semantics, transaction control owned by `Schema.migrate`).
3. **Regression test** — `tools/test_sqlite_conn.py` (11 tests, all pass):
   - writer sets WAL + synchronous=NORMAL; reader inherits WAL; row factory
     default; invalid mode rejected;
   - board, chat catalogue, and goal DBs (migrated via the migrations
     registry) opened through the factory return `PRAGMA journal_mode` = wal;
   - readonly connection cannot write (OperationalError at connection level)
     and a missing file is an error, not a new database;
   - context manager closes on success (commit visible, connection closed →
     ProgrammingError) and on exception (rollback: table exists but empty,
     connection closed). Note: DDL is not rolled back in SQLite, so the
     exception test creates the table outside the manager and rolls back an
     INSERT inside it.
4. **Fixed missing imports** — `tools/board_query.py`, `tools/board_insight.py`,
   and `tools/board_search.py` used `sqlite_conn` without importing it
   (iteration-1 bug; ~30 tools tests failed with NameError). Added
   `from tools import sqlite_conn` to each.
5. **Docstrings updated** — `tools/board_query.py` and `tools/board_insight.py`
   read-only contract sections now reference the factory instead of the raw
   URI form.
6. **Verification** —
   - `python run_tests.py --python-only`: all suites PASS (tests, feeder,
     tools, ralphman; ~401+ tests).
   - `python -m unittest discover -s ralph2/tests -t .`: 21 tests OK.
   - Server-mode import check (only `ralphman/` on sys.path): `board`,
     `chats`, `board_api`, `scheduler_service`, `ralph2.sinks` all import.
   - Grep: no production `sqlite3.connect` remains outside
     `ralphman/migrations/registry.py` (only docstring mentions in
     `chats.py`, `board_query.py`, `board_insight.py`).

## Iteration 3 (done)

Verified final state and committed:
- Grep confirms no production `sqlite3.connect` outside
  `ralphman/migrations/registry.py` (only a docstring mention in chats.py).
- `tools/test_sqlite_conn.py`: 11 tests OK.
- `python run_tests.py --python-only`: all suites PASS.
- `python -m unittest discover -s ralph2/tests -t .`: 21 tests OK.
- Committed as 738b9a9.

## Goal status: complete

All Definition-of-done items satisfied. Workspace committed.

## Stuck

- Iteration: 2
- Identical results: 4
- Do not retry unchanged. Change approach or declare the blocker.

Command:

```text
cd /c/systems/loops && git add -A && git commit -m "Route all production SQLite connections through tools/sqlite_conn factory

- Add tools/sqlite_conn.py: connect() (writer/reader/readonly modes with
  WAL+synchronous pragmas, busy timeout, row factory, ro URI construction)
  and connection() context manager (commit/rollback/always-close).
- Migrate all production sqlite3.connect call sites (board, board_api,
  chats, scheduler_service, ralph2/sinks, board_tools, board_query,
  board_insight, board_search) to the factory; migrations/registry.py
  keeps its own creation with a deliberate-exclusion comment.
- Add tools/test_sqlite_conn.py regression tests (WAL on board/catalogue/
  goal DBs, readonly cannot write, context manager closes on success and
  exception).
- Fix missing sqlite_conn imports in board_query/board_insight/board_search." && git log --oneline -1
```

Last result:

```text
exit_code: 0
output:
tools pkg path: ['C:\\systems\\loops\\tools']
sqlite_conn file: C:\systems\loops\tools\sqlite_conn.py
```
