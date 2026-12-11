# Goal 69: Chat position column — migration, store ordering, and reorder

Depends on nothing. Goals 70 (API) and 71 (UI) depend on this goal.

## Context

The chat list (`data/chats.db`, catalogue table `chats`) is ordered
implicitly by `created ASC, id ASC` (`ChatStore.list_chats` in
`ralphman/chats.py`). The board already solved the same problem:
`cards.position` is a REAL with midpoint-insert semantics
(`BoardStore.reorder` in `ralphman/board.py` — O(1) writes, no
renumbering, no history row for a pure reorder). This goal brings the
same scheme to the chats catalogue.

## What to build

1. **Migration 3 on `CHATS_SCHEMA`** (`ralphman/migrations/chat_migrations.py`):
   `migrations.add_column(conn, "chats", "position", "REAL")`, following
   the exact conventions of migration 2 (`_add_classified_column`).
   Backfill existing rows so the current creation order is preserved:
   assign positions in `created ASC, id ASC` order (e.g. 1.0, 2.0, 3.0
   …) inside the migration body. New databases get the column via the
   migration itself; no separate snapshot exists.

2. **Store changes** (`ralphman/chats.py`):
   - `list_chats()` orders by `position ASC, id ASC` and includes
     `position` in the returned dicts (the catalogue is a UI contract;
     keep hiding the internal `classified` flag).
   - `create_chat()` appends at the end: position = last position + 1
     (same convention as the board's `endPosition`).
   - New `reorder_chat(chat_id, position)` — sets the chat's position
     (used as-is, no column concept here, mirroring
     `BoardStore.reorder`'s `column=None` path). Raises the existing
     not-found error for unknown ids. No history/log concept exists for
     chats; do not add one.
   - `rename_chat`/`delete_chat`/`_touch` keep working unchanged —
     verify they don't break on the new column.

3. **Tests** (`ralphman/tests/test_chats.py`, and
   `ralphman/tests/test_migrations.py` if it covers schema versions):
   - fresh store: chats are created with increasing positions;
   - `list_chats` returns position and orders by it;
   - `reorder_chat` moves a chat between two others (midpoint values
     land correctly);
   - unknown chat id raises;
   - migration backfill: a catalogue DB created with the old schema
     (user_version 2, rows without position) migrates to version 3 and
     existing chats keep their creation order with distinct positions.

## Constraints

- Never edit a shipped migration; append migration 3.
- Do not change the per-chat message database schema.
- Do not touch the board code — it is the reference, not the target.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `chats.position` exists (REAL), existing rows backfilled in creation
  order, new chats append at the end, `list_chats` orders by position
  and exposes it, `reorder_chat` works, and all tests pass.