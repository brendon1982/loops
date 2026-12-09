# Progress

## Goal: `board_query` read-only SQL tool — DONE

### What was built

- **`tools/board_query.py`** — new module with `TOOL_SPEC_QUERY` /
  `BOARD_QUERY_TOOL_SPECS` and the pure function `board_query(store, db,
  sql, limit=None)` returning a result string (errors always `error: ...`).
  - `db` argument: `board` (catalogue) or `goal:<card_id>` (card's goal
    db; nonexistent card or missing goal db is an error, never created).
  - Statement validation: comments (`--`, `/* */`) stripped (string
    literals respected), exactly one statement (semicolon outside a
    literal must be trailing), first keyword must be `SELECT` or `WITH`.
  - Read-only connection: `sqlite3.connect("file:...?mode=ro", uri=True)`
    — writes fail at the connection level; URI form without
    `SQLITE_OPEN_CREATE` also guarantees a missing file is never created.
  - Row cap: default 100, `limit` argument clamped to hard max 500;
    explicit `... truncated: more rows exist (limit=N)` marker when hit.
  - Output format (documented in the tool description): JSON lines — one
    compact JSON object per row, keys are column names — after a header
    line with row count / truncation / limit.
- **`tools/core.py`** — `board_query` added to `_BOARD_CORE_DISPATCH`
  (dispatch + metadata labelling already route via `BOARD_TOOLS`).
- **`tools/chat_registry.py`** — `BOARD_QUERY_TOOL_SPECS` appended to
  `TOOLS` (chat-only; loop registry untouched).
- **`tools/test_tools.py`** — expected registered-tool-name lists updated
  to include `board_query` (both occurrences).

### Tests

- **`tools/test_board_query.py`** — 27 tests covering: SELECT on board
  db and goal db (incl. CTE, trailing semicolon, comments, empty
  result); rejection of INSERT/UPDATE/DELETE/DROP/ATTACH/CREATE/PRAGMA
  (with and without leading comments); rejection of multiple statements;
  semicolon inside a string literal; nonexistent goal card; missing goal
  db; bad limit; truncation marker at default and explicit limits and
  limit clamping; connection-level read-only proof (direct `mode=ro`
  write attempts raise `sqlite3.OperationalError`, db bytes unchanged);
  read-only connection refuses to create a missing database; dispatch
  through `execute_tool()`; broken store degrades to error string;
  not dispatchable in the loop registry.

### Verification

- `python -m unittest discover -s tools` — 186 tests OK.
- `python -m unittest discover -s tests` — 27 tests OK.
- `python run_tests.py` — feeder/tools/ralphman/js all PASS.