# Goal: Board tools — tags

Add a `board_tag` tool as a first-class tool call plus tag filtering on
`board_list`, backed by new tables in the board catalogue database.
Follow the same conventions as the existing board tools (TOOL_SPEC +
pure function returning a result string + registration in `TOOLS`,
`execute_tool()`, and `tool_metadata()` in the chat registry,
`tools/chat_registry.py` — board tools are chat-only, never registered
for the loops).

## What to build

1. **Migration** (append to the board schema in
   `ralphman/migrations/board_migrations.py`; never edit shipped
   migrations):
   - `tags` (`id`, `name` UNIQUE) and `card_tags` (`card_id`, `tag_id`,
     `created`) tables. `card_tags.card_id` is deliberately NOT a
     foreign key so tag rows clean up gracefully when a card is deleted
     (delete the `card_tags` rows on card deletion; orphan tag names may
     remain).

2. **Store methods** in `ralphman/board.py`:
   - `add_tags(card_id, names)`, `remove_tags(card_id, names)`,
     `tags_for_card(card_id)`, `cards_with_tag(name)`.
   - Tag names are normalised (trimmed, lowercased) and created on
     demand.

3. **Tool** `tools/board_tag.py`:
   - Args: `card_id`, `add` (comma-separated names), `remove`, or
     neither for listing the card's current tags.
   - Output: the card's tag list after the operation (or for listing).

4. **`board_list` extension**: add an optional `tag` argument that
   filters the listing to cards carrying that tag.

## Constraints

- Stdlib only. Migrations follow the append-only convention with
  step-up tests.
- Use the defensive store helper in the tool; errors are result strings.
- Deleting a card removes its `card_tags` rows.

## Definition of done

- Migration step-up tests pass for existing and fresh databases.
- Store methods unit-tested (add/remove/list/filter, normalisation,
  cleanup on card deletion).
- `board_tag` is registered and dispatchable; `board_list --tag`
  filtering tested.
- All existing tests pass, plus the new ones.