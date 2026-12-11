# Progress — Goal 47: Persist token usage on chat assistant messages

## Done

1. **Migration** (`ralphman/migrations/chat_migrations.py`): added
   migration 2 to the `chat-messages` schema — `ALTER TABLE messages ADD
   COLUMN usage TEXT` (nullable, via `migrations.add_column`). Additive,
   idempotent, no other tables touched. Old per-chat databases migrate
   lazily on first connect via `_migrate_chat_db`.
2. **Store API** (`ralphman/chats.py`):
   - `add_message(..., usage=None)` serialises the dict to JSON on write
     (NULL when absent/empty); ordering/seq/batching untouched.
   - `list_messages` / `_message_from_row` parse the column back into a
     `usage` dict; the key is absent when the column is null.
3. **Engine wiring** (`ralphman/chat_engine.py::run_chat_turn`): the
   `usage` from each `chat_fn` result (goal 46) is passed to `_add` for
   both assistant messages (tool-call turns and the final reply). When
   usage is absent/None nothing is stored (no empty dict).
4. **Tests**:
   - `test_chats.py`: extended the old-bootstrap per-chat database test
     (usage column added, old message has no usage key); added
     round-trip and no-usage tests.
   - `test_chat_engine.py`: `test_usage_is_stored_on_assistant_messages`
     (tool-call turn + final reply both carry usage) and
     `test_missing_usage_stores_nothing`.

## Verification

- `python -m unittest tests.test_chats tests.test_chat_engine tests.test_migrations` — OK (109 tests).
- `python run_tests.py` — 12/12 test files passed (two earlier runs showed
  flaky failures in unrelated timing-sensitive modules —
  test_consumer_shutdown, test_board_sse — which pass in isolation and on
  re-run; not related to this change).

## Status

Goal complete; ready to commit.