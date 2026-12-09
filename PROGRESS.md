# Progress: Board tools — comments

## Done

- **Migration** (`ralphman/migrations/board_migrations.py`): appended
  migration 7 `create card_comments table` (`id`, `card_id`, `author`,
  `text`, `created`) with `idx_card_comments_card_id`; `card_id` is
  deliberately not a foreign key. Board schema latest version is now 7.
- **Store methods** (`ralphman/board.py`): `add_comment(card_id, author,
  text)` (author defaults to `assistant`, empty text raises, returns the
  stored row) and `comments_for_card(card_id)` (oldest first).
  `delete_card` now also removes the card's `card_comments` rows.
- **Tool** (`tools/board_comment.py`): `board_comment` with `card_id`,
  optional `add` (comment text) + `author` (default `assistant`), or
  neither for listing. Output is the card's comment list after the
  operation (`[timestamp] author: text` lines). Errors are result
  strings; commenting is allowed on cards in any column.
- **Registration**: `BOARD_COMMENT_TOOL_SPECS` appended to the chat
  registry `TOOLS`; dispatch branch added to `_BOARD_CORE_DISPATCH` in
  `tools/core.py` (labelling already covered by the generic per-card
  branch; `board_comment` was already in `BOARD_TOOLS` /
  `BOARD_CARD_TOOLS` / intent signatures).
- **Visibility**: `board_read` output gains a `comments:` section
  (`_fmt_comment_rows`, `(no comments)` when empty).
- **Tests**:
  - `ralphman/tests/test_board_migrations.py`: version bumps to 7,
    fresh-DB table/column assertions, new `test_step_up_from_version_6`.
  - `ralphman/tests/test_board.py`: comment store tests (add, default
    author, empty-text error, unknown-card error, oldest-first ordering,
    per-card scoping, cleanup on card deletion).
  - `tools/test_board_comment.py`: listing, add (default/explicit
    author), append-only, any-column, errors, chat-registry dispatch,
    broken-store degradation, loop-registry non-dispatch, `board_read`
    comments section.
  - `tools/test_tools.py`: registry name lists updated.

## Verification

`python run_tests.py` — total PASS (tools, ralphman, js, feeder, tests).