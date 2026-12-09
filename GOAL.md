# Goal: Board tools — full-text search (FTS5)

Add a `board_search` tool as a first-class tool call: full-text search
over card titles, descriptions, and goal bodies, backed by a new FTS5
index in the board catalogue database. Follow the same conventions as
the existing board tools (TOOL_SPEC + pure function returning a result
string + registration in `TOOLS`, `execute_tool()`, and `tool_metadata()`
in the chat registry, `tools/chat_registry.py` — board tools are
chat-only, never registered for the loops).

## What to build

1. **Migration** (append to the board schema in
   `ralphman/migrations/board_migrations.py`; never edit shipped
   migrations):
   - An FTS5 virtual table indexing card `title` and `description`, plus
     the goal `title` and `body` from each card's goal database. Because
     FTS5 lives in one database while goal text lives in per-card
     databases, the index must be a single FTS table in the board
     database with columns `(card_id, source, text)` where `source` is
     `card` or `goal`, kept in sync by explicit rebuild/refresh calls
     from the store (triggers cannot reach across databases).
   - Add store methods to `ralphman/board.py`: `rebuild_search_index()`
     (full rebuild from cards + goal DBs) and incremental refresh hooks
     called from `create_card`, `update_card`, `delete_card`, and goal
     text writes.
   - One-time bootstrap: on first store construction after the
     migration, if the index is empty but cards exist, rebuild it.

2. **Tool** `tools/board_search.py`:
   - Args: `query` (required; passed to FTS5 MATCH), `column` (optional
     filter), `limit` (default 20).
   - Output: matching cards with the matched snippet, ordered by FTS5
     rank; each result shows card id, title, column, and which source
     matched.
   - Invalid MATCH syntax returns a clear `error: ...` string (FTS5
     query errors must not escape as exceptions).

## Constraints

- Stdlib only. Migrations follow the append-only convention with
  step-up tests (existing databases migrate cleanly; fresh databases
  build the index).
- Use the defensive store helper in the tool; errors are result strings.

## Definition of done

- Migration step-up tests pass for both an existing populated database
  and a fresh one.
- Index stays correct across create/update/delete of cards and goal
  text edits (unit-tested).
- `board_search` is registered and dispatchable; tests cover matching,
  ranking order, column filtering, empty results, and invalid query
  syntax.
- All existing tests pass, plus the new ones.