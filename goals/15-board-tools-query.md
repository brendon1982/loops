# Goal: Board tools — read-only SQL query tool

Add a `board_query` tool as a first-class tool call: guarded,
read-only SQL over the board databases, following the same conventions
as the existing board tools (TOOL_SPEC + pure function returning a
result string + registration in `TOOLS`, `execute_tool()`, and
`tool_metadata()` in the chat registry, `tools/chat_registry.py` —
board tools are chat-only, never registered for the loops).

## Tool to add

**`board_query`** — run a read-only SQL statement.
- Args:
  - `db`: either `board` (the catalogue database) or `goal:<card_id>`
    (that card's goal database).
  - `sql`: the statement to run.
- Enforcement (all must hold, each with a clear `error: ...` message):
  - Exactly one statement; no semicolon-separated batches.
  - The statement must begin with `SELECT` or `WITH` (after stripping
    whitespace and comments).
  - Open the connection in read-only mode (SQLite URI `mode=ro`) so
    writes are impossible even if the statement check is bypassed.
  - Cap returned rows (default 100, configurable via a `limit` argument
    up to a hard maximum); append an explicit truncation marker when the
    cap is hit.
- Output: column names + rows rendered as a compact table or JSON lines
  (pick one and document it in the tool description).

## Constraints

- The tool must never mutate any database, and must never create one
  (querying `goal:<card_id>` for a nonexistent card is an error).
- Use the defensive store helper for path resolution; a missing or
  broken store produces an `error: ...` result string.
- Stdlib only.

## Definition of done

- `board_query` is registered and dispatchable through `execute_tool()`.
- Unit tests cover: a working SELECT on the board db and on a goal db;
  rejection of INSERT/UPDATE/DELETE/DROP/ATTACH; rejection of multiple
  statements; rejection of a nonexistent goal card; row-cap truncation
  marker; and a test proving the connection is read-only (a write
  attempt fails at the connection level, not just the parser).
- All existing tests pass, plus the new ones.