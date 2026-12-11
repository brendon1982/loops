# Goal F1: Compaction storage — stripped tool-result markers on the chat

First goal of the chat compaction series (F1–F4). Compaction lets the
model drop old tool results from the API view of a conversation,
replaced by a summary it writes itself. This goal is the storage
layer only: recording which tool results have been compacted, and
exposing them to the message builder. No tool, no UI, no engine
trigger yet.

## Background

Token spend in a chat is dominated by tool results (each capped at
`maxOutput`, dozens per session). The compaction design (settled):
the model calls a `compact` tool choosing tool-result ids to drop and
supplying a summary as a parameter; the summary rides in the compact
tool's own result message; the chosen tool results disappear from the
API view. Stripping must happen in `build_chat_messages`
(`ralphman/chat_engine.py`), never by deleting stored messages — the
UI transcript stays whole.

## What to build

1. **Migration.** Add a `compacted` marker to the chat's storage.
   Recommended shape: a nullable `compacted_summary` TEXT column on
   the `messages` table (set on the compact tool's message when goal
   F2 lands) **plus** a per-chat record of stripped tool-call ids.
   Simplest durable shape for the ids: a new nullable `compactions`
   table (`chat_id`-scoped is implicit — it lives in the per-chat DB:
   `id`, `tool_call_id`, `summary`, `created`), or a JSON column on
   the chats catalogue. Pick one, justify it in the goal's completion
   comment, and follow the existing migration machinery
   (`ralphman/migrations/`, `user_version` stamping — the `usage`
   column from goal 47 is the pattern).

2. **Store API** (`ralphman/chats.py`):
   - `record_compaction(chat_id, tool_call_ids, summary)` — persists
     the marker(s) and summary;
   - `list_compactions(chat_id)` — returns the recorded compactions
     (ids + summary), oldest first;
   - both tolerate an empty/unknown chat gracefully per the store's
     existing error conventions.

3. **Message builder awareness** (`ralphman/chat_engine.py::
   build_chat_messages`): accept an optional `compactions` argument
   (list of recorded compactions). When present, the builder marks
   which tool messages are stripped — but does not yet strip them
   (that is goal F3's job, which wires the builder into the turn).
   For this goal: the builder gains the ability to *identify* stripped
   tool messages (e.g. tag them or skip them behind a flag that
   defaults to off), so F3 only has to flip the wiring.

4. **Tests:**
   - migration on an old chat DB; old messages readable unchanged;
   - `record_compaction` / `list_compactions` round-trip, including
     multiple compactions accumulating;
   - `build_chat_messages` with compactions present and the stripping
     flag off produces the unchanged message list.

## Constraints

- Additive migration only; no changes to message ordering, seq
  semantics, or the batching/commit behaviour.
- Do not delete or modify any stored message.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Compactions persist per chat and are readable; the builder can
  identify stripped tool messages but behaviour is unchanged until
  F3 wires it.