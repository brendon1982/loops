# Progress — Goal F1: Compaction storage

## Status: COMPLETE (pending final commit)

## What was built

1. **Migration** (`ralphman/migrations/chat_migrations.py`):
   - New `chat-messages` migration **0003** "create compactions table":
     `compactions (id INTEGER PK AUTOINCREMENT, tool_call_ids TEXT NOT NULL,
     summary TEXT NOT NULL DEFAULT '', created REAL NOT NULL)` in the
     per-chat database.
   - **Justification for the shape**: chose the new `compactions` table
     over a JSON column on the chats catalogue. The per-chat DB is
     implicitly chat-scoped (no chat_id column needed), the table is
     append-only and queryable (id ordering = oldest-first), and it
     keeps the catalogue contract untouched. The `compacted_summary`
     column on `messages` is deliberately deferred to F2, which is the
     goal that actually writes the compact tool's message.
   - Additive only: messages table untouched, no backfill, no ordering
     or batching changes.

2. **Store API** (`ralphman/chats.py`):
   - `record_compaction(chat_id, tool_call_ids, summary)` — inserts one
     row (ids as JSON), returns the record; same durability/locking
     pattern as `add_message` (`_chat_lock`, `_chat_busy`, per-write
     commit).
   - `list_compactions(chat_id)` — records oldest-first by id, read-lock
     pattern of `list_messages`.
   - Unknown chat → `ChatNotFoundError` (existing convention, via
     `_connect_chat`'s existence check). Helper `_compaction_from_row`
     mirrors `_message_from_row`'s defensive JSON handling.

3. **Message builder** (`ralphman/chat_engine.py`):
   - `build_chat_messages(..., compactions=None, strip_compacted=False)`.
   - New helper `stripped_tool_call_ids(compactions)` → set of ids.
   - With the flag off (default) the output is byte-identical to before;
     with the flag on, tool messages whose `tool_call_id` is compacted
     are dropped. F3 only has to pass the chat's compactions and flip
     the flag.

4. **Tests**:
   - `test_chats.py`: `CompactionStorageTest` — v2→v3 migration on an
     old chat DB (messages unchanged, compactions table empty),
     record/list round-trip, accumulation oldest-first, empty ids/
     summary, persistence across store instances, per-chat isolation,
     unknown-chat errors, delete removes with the DB. Updated the
     old-code migration test to assert the compactions table exists.
   - `test_chat_engine.py`: `BuildChatMessagesCompactionTest` —
     compactions present + flag off = unchanged list; flag on drops
     compacted tool messages; helper set semantics.

## Verification

- `python -m unittest tests.test_chats tests.test_chat_engine tests.test_migrations` → 131 tests OK.
- `python run_tests.py` → 16/16 test files passed, RESULT: PASS (js: PASS).