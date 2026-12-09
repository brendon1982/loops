# Goal: Board tools — comments

Add a `board_comment` tool as a first-class tool call plus a comments
table in the board catalogue database: annotations that travel with a
card (decisions, caveats, context) instead of living only in chat
transcripts. Follow the same conventions as the existing board tools
(TOOL_SPEC + pure function returning a result string + registration in
`TOOLS`, `execute_tool()`, and `tool_metadata()` in the chat registry,
`tools/chat_registry.py` — board tools are chat-only, never registered
for the loops).

## What to build

1. **Migration** (append to the board schema in
   `ralphman/migrations/board_migrations.py`; never edit shipped
   migrations):
   - `card_comments` (`id`, `card_id`, `author`, `text`, `created`).
     `card_id` is deliberately NOT a foreign key; deleting a card
     removes its comment rows.

2. **Store methods** in `ralphman/board.py`:
   - `add_comment(card_id, author, text)`, `comments_for_card(card_id)`
     (oldest first). Comments are append-only: no update or delete of
     individual comments in this goal.

3. **Tool** `tools/board_comment.py`:
   - Args: `card_id`, `add` (comment text), `author` (optional, default
     `assistant`), or neither for listing the card's comments.
   - Output: the card's comment list after the operation (or for
     listing), each with author, text, and timestamp.

4. **Visibility**: `board_read` output gains a `comments` section
   showing the card's comments.

## Constraints

- Stdlib only. Migrations follow the append-only convention with
  step-up tests.
- Use the defensive store helper in the tool; errors are result strings.
- Commenting is allowed on cards in any column (unlike edits, which are
  backlog-only) — context can be added at any time.

## Definition of done

- Migration step-up tests pass for existing and fresh databases.
- Store methods unit-tested (add/list ordering, cleanup on card
  deletion).
- `board_comment` is registered and dispatchable; `board_read` shows
  comments.
- All existing tests pass, plus the new ones.