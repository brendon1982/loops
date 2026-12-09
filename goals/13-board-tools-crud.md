# Goal: Board tools — core CRUD (list, read, create, update, delete, move)

Add the six core board tools as first-class tool calls, following the
conventions established by the foundation work (TOOL_SPEC + pure function
returning a result string + registration in `TOOLS`, `execute_tool()`,
and `tool_metadata()` in the chat registry (`tools/chat_registry.py`)).

## Tools to add (one module each under `tools/`)

1. **`board_list`** — list cards.
   - Args: `column` (optional filter), `search` (optional substring on
     title), `limit` (optional).
   - Output: cards grouped by column in board order; each card shows id,
     title, position, workspace, instance, created/updated, exit_status.

2. **`board_read`** — full detail for one card.
   - Args: `card_id`, or `title` for unique-title lookup (error if the
     title matches zero or multiple cards).
   - Output: catalogue record + the goal text (title/body/prompt from the
     card's goal database) + the most recent history rows.

3. **`board_create`** — create a card.
   - Args: `title` (required), `description`, `goal_title`, `body`,
     `prompt`, `column` (default `backlog`; `todo` is allowed and queues
     the card immediately), `workspace`, `instance`, `position` (optional
     insert slot within the column).
   - Output: the created card record. The per-card goal database is
     created eagerly by `BoardStore.create_card`; the tool then writes
     the goal text (title/body/prompt) into it.

4. **`board_update`** — edit an editable card.
   - Args: `card_id`, any of `title`, `description`, `goal_title`,
     `body`, `prompt`.
   - Rule: only cards in `backlog` are editable; for any other column
     return a clear error string.

5. **`board_delete`** — delete a card and its goal database.
   - Args: `card_id`. `card_history` rows survive (append-only log).

6. **`board_move`** — move or reorder a card.
   - Args: `card_id`, `column`, optional `position` (insert slot).
   - Movement reason recorded as `user`.

## Constraints

- Use the defensive store helper from the foundation work; a missing or
  broken store must produce an `error: ...` result string, never an
  exception escaping the tool.
- All errors are returned as `error: ...` strings (matching the existing
  tools' style).
- `tool_metadata()` labels name the real target, e.g.
  `board_create "Fix SSE dedupe"` or `board_move <card_id> -> todo`.
- Stdlib only.

## Definition of done

- All six tools are registered and dispatchable through `execute_tool()`.
- Unit tests cover: each tool's happy path, the backlog-only edit rule,
  unique-title lookup (zero/multiple/one matches), invalid column and
  unknown card errors, and the broken-store degradation.
- All existing tests pass, plus the new ones.