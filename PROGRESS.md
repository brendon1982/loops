# Progress

## Goal
Convert `ralphman/chats.py` from `CREATE TABLE IF NOT EXISTS` bootstrap to
the migrations utility (schemas `"chats"` and `"chat-messages"`).

## Status: COMPLETE

## Done
- Created `ralphman/chat_migrations.py`: migration 0001 for both schemas
  (`chats` catalogue table, `chat-messages` messages table), registered in
  the migrations registry. Bodies use `CREATE TABLE IF NOT EXISTS` so
  legacy databases (user_version 0, table already present) are stamped by
  migration 0001 with no schema change.
- `chats.py`: removed `_init_catalogue()` and `_init_chat_db()`; added
  `_migrate_catalogue()` (eager, at `ChatStore.__init__`) and
  `_migrate_chat_db()` (lazy, on first connect in `_connect_chat()`).
  `create_chat()` touches `_connect_chat()` once so the per-chat DB file
  still exists right after creation. No `CREATE TABLE` statements remain
  in `chats.py` (only docstring mentions).
- `ralphman/tests/test_chats.py`: added tests — fresh store databases at
  latest version; catalogue migrated eagerly at init; old-code catalogue
  DB stamped with schema unchanged and no data loss; old-code per-chat DB
  stamped on connect with schema unchanged, data intact, writes still
  work. Final fix: the old-code per-chat test now triggers the store's
  lazy connect (`list_messages`) before inspecting `user_version`, since
  migration happens on connect.

## Verification (final run)
- `python -m unittest ralphman.tests.test_chats`: 36 tests OK.
- `python -m unittest discover -s ralphman/tests -p "test_*.py"`: 192 tests OK.
- `python -m unittest test_ralph_feeder`: 27 tests OK.
- Acceptance criteria met: no CREATE TABLE in chats.py; eager catalogue
  migration at init; lazy per-chat migration on connect; legacy databases
  migrated without schema change or data loss.