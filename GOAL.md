# Goal: Board tools — card links (data model + tool)

Add a `board_link` tool as a first-class tool call plus a relations
table in the board catalogue database. This goal ships the data model
and the tool only — the scheduler does NOT read links yet (dependency
gating is a separate, later change). Follow the same conventions as the
existing board tools (TOOL_SPEC + pure function returning a result
string + registration in `TOOLS`, `execute_tool()`, and
`tool_metadata()` in the chat registry, `tools/chat_registry.py` —
board tools are chat-only, never registered for the loops).

## What to build

1. **Migration** (append to the board schema in
   `ralphman/migrations/board_migrations.py`; never edit shipped
   migrations):
   - `card_links` (`id`, `from_id`, `to_id`, `kind`, `created`) with
     `kind` in `depends_on|related_to|blocks` and a UNIQUE constraint on
     `(from_id, to_id, kind)`. `from_id`/`to_id` are deliberately NOT
     foreign keys (the log-style tables in this schema outlive cards);
     deleting a card removes its link rows.

2. **Store methods** in `ralphman/board.py`:
   - `add_link(card_id, link_to, kind)`, `remove_link(card_id, link_to,
     kind=None)` (None removes all links of that kind in either
     direction), `links_for_card(card_id)`.
   - **Cycle detection**: refuse to add a `depends_on` or `blocks` link
     that would create a cycle (raise ValueError with a clear message);
     `related_to` is symmetric and exempt.
   - **Self-links** are refused for all kinds.

3. **Tool** `tools/board_link.py`:
   - Args: `card_id`, `link_to`, `kind`, `remove` (optional: remove this
     link, or all links of `kind` when `link_to` is omitted), or neither
     for listing the card's links.
   - Output: the card's link list after the operation, each entry
     resolved to the linked card's title (or `(deleted)` when the card
     no longer exists).

4. **Visibility**: `board_read` output gains a `links` section showing
   the card's links with kinds and target titles.

## Constraints

- Stdlib only. Migrations follow the append-only convention with
  step-up tests.
- Use the defensive store helper in the tool; errors are result strings.
- No scheduler behaviour changes in this goal.

## Definition of done

- Migration step-up tests pass for existing and fresh databases.
- Store methods unit-tested: add/remove/list, duplicate rejection,
  self-link rejection, cycle detection for `depends_on` and `blocks`
  (including two-card and three-card cycles), cleanup on card deletion.
- `board_link` is registered and dispatchable; `board_read` shows links.
- All existing tests pass, plus the new ones.