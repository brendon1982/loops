# Goal 47: Persist token usage on chat assistant messages

Depends on goal 46 (usage captured by `shared/api_client.py::chat`).

The chat store (`ralphman/chats.py`, per-chat SQLite databases) records
every message but knows nothing about token usage. Persist the usage
from each model call on the assistant message that produced it, so the
history carries a point-in-time series of context sizes.

## What to build

1. **Migration.** Add a nullable `usage` column (JSON text) to the
   `messages` table via the existing migration machinery
   (`ralphman/migrations/`, `user_version` stamping — see
   `CHAT_MESSAGES_SCHEMA` and how `_migrate_chat_db` in `chats.py`
   applies it). Old databases must migrate cleanly on first connect.

2. **Store API.**
   - `add_message(chat_id, role, content, ...)` accepts an optional
     `usage` dict; it is serialised to JSON on write. Only assistant
     messages will carry it in practice, but the column is generic.
   - `_message_from_row` / `list_messages` return the parsed `usage`
     dict (or None when the column is null).

3. **Chat engine wiring.** In `ralphman/chat_engine.py::run_chat_turn`,
   every model call returns a message that may carry `usage` (goal 46).
   Pass it through to `_add("assistant", ...)` for both assistant
   messages (the tool-call turns and the final reply). When usage is
   absent, store nothing — do not write an empty dict.

4. **Tests:**
   - an old-format chat database migrates and old messages read back
     with `usage=None`;
   - usage round-trips through `add_message` / `list_messages`
     (dict in, dict out);
   - `run_chat_turn` with a fake `chat_fn` that returns usage stores it
     on the assistant messages; a fake without usage stores nothing.

## Constraints

- The migration must be additive and idempotent; no schema changes to
  other tables.
- Do not change the message ordering, the seq semantics, or the
  batching/commit behaviour of `add_message`.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Assistant messages persist and return their usage; pre-existing
  chats and messages are untouched and readable.
- New tests cover migration, round-trip, and engine wiring.