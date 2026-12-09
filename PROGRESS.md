# Progress: Board tools — tags

## Iteration 1 — COMPLETE

All work implemented and verified.

### Changes

1. **Migration** (`ralphman/migrations/board_migrations.py`): appended
   migration 5 (`create tags and card_tags tables`) to the board schema
   (now version 5). `tags(id, name UNIQUE)`; `card_tags(card_id,
   tag_id, created)` with PK `(card_id, tag_id)` and an index on
   `tag_id`. `card_tags.card_id` is deliberately NOT a foreign key to
   `cards` (only `tag_id` references `tags`), so tag rows clean up
   gracefully on card deletion. Docstring design notes updated.

2. **Store** (`ralphman/board.py`): added `_normalise_tag_names()`
   helper (trim, lowercase, drop empties, dedupe, first-seen order) and
   methods `add_tags`, `remove_tags`, `tags_for_card`,
   `cards_with_tag` (board order). `delete_card` now also deletes the
   card's `card_tags` rows (orphan tag names may remain).

3. **Tool** (`tools/board_tag.py`): `TOOL_SPEC_TAG` + pure
   `board_tag(store, card_id, add, remove)` returning the card's tag
   list after the operation (or for listing). Comma-separated
   `add`/`remove`; errors are `error: ...` strings; `BOARD_TAG_TOOL_SPECS`
   list for the registry-append convention.

4. **`board_list` extension** (`tools/board_tools.py`): optional `tag`
   argument filtering via `store.cards_with_tag` (normalised),
   combinable with `column`/`search`/`limit`.

5. **Registration**: dispatch branch for `board_tag` and the `tag`
   argument for `board_list` in `tools/core.py` (`_BOARD_CORE_DISPATCH`;
   `board_tag` was already in `BOARD_TOOLS`/`BOARD_CARD_TOOLS`); spec
   appended to `TOOLS` in `tools/chat_registry.py` (chat-only).

### Tests

- `ralphman/tests/test_board_migrations.py`: version bumps to 5, fresh
  DB table/column assertions, new `test_step_up_from_version_4`
  (incl. FK check that `card_tags.card_id` is not an FK).
- `ralphman/tests/test_board.py`: 13 new tag tests (add/remove/list/
  filter, normalisation, idempotence, single-string names, unknown
  card raises, cleanup on card deletion).
- `tools/test_board_tag.py`: 22 new tests (list/add/remove/multi-name/
  normalisation/errors, chat-registry dispatch, broken-store
  degradation, loop-registry exclusion, `board_list --tag` filtering).
- `tools/test_tools.py`: TOOLS name lists updated to include
  `board_tag`.

### Verification

- `python run_tests.py --python-only`: all suites PASS (tests, feeder,
  tools, ralphman — 355 tests).
- `python run_tests.py --js-only`: PASS.