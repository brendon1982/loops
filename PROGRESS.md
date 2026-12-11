# Progress — Goal 69: Chat position column

## Status: COMPLETE

## Done

1. **Migration 3** (`ralphman/migrations/chat_migrations.py`):
   `_add_position_column` — `migrations.add_column(conn, "chats", "position", "REAL")`
   plus a backfill assigning positions 1.0, 2.0, 3.0 … in `created ASC, id ASC`
   order. Appended to `CHATS_SCHEMA`; shipped migrations untouched.

2. **Store** (`ralphman/chats.py`):
   - `list_chats()` orders by `position ASC, id ASC` and returns `position`
     (still hides `classified`).
   - `create_chat()` appends at the end (last position + 1) and returns the
     position.
   - New `reorder_chat(chat_id, position)` — position used as-is (mirrors
     `BoardStore.reorder`'s `column=None` path), raises `ChatNotFoundError`
     for unknown ids, no history concept added.
   - `get_chat` also exposes `position`; `rename_chat`/`delete_chat`/`_touch`
     verified working with the new column.

3. **Tests** (`ralphman/tests/test_chats.py`):
   - increasing positions on create; list orders by position and exposes it;
     reorder between two others (midpoint values); unknown id raises;
     rename/delete still work; v2 catalogue (user_version 2, no position
     column) migrates to 3 with distinct positions preserving creation order;
     updated the legacy-bootstrap column assertion to include `position`.

## Verification

- `python -m unittest ralphman.tests.test_chats` — 49 tests OK.
- `python run_tests.py` — full suite PASS (15/15 files, js PASS).