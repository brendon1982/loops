# Goal 68: Publish a compaction_recorded event from the chat engine

Bug context: after the compact tool runs, tool-result bubbles in the
currently-open chat do not show the "compacted" marker until the user
switches away from the chat and back. Root cause: the `compacted`
display flag is only applied on full chat fetches
(`ralphman/chat_api.py::get_chat` -> `_mark_compacted_messages`), while
live SSE `message` events (`ralphman/chat_engine.py::_add`) emit raw
stored messages with no `compacted` field. This goal is the server half
of the fix: publish an event the moment a compaction is recorded so
every connected tab can update in place. Goal 69 does the client half.

## Budget

Maximum 10 iterations, 50 steps per iteration. This is a small,
well-scoped change; do not spend iterations beyond the steps below.

## Current behavior (read this first)

- `ralphman/chat_engine.py::_make_compact_fn` (~line 382) builds the
  `compact(summary)` callable for one chat turn. It collects every
  eligible tool-result id and calls `store.record_compaction(chat_id,
  ids, summary)` (~line 430). Nothing is published to the stream at
  that moment.
- `ralphman/chat_engine.py::_add` (~line 507) persists each message and
  emits a `message` event via the turn's `emit` callable.
- The engine already publishes chat-level events through the shared
  bus: see the `chat_updated` publish via `events_module.bus.publish`
  (~line 370). Use the same mechanism so the event reaches every tab,
  not just the one that initiated the turn.
- `ralphman/chat_api.py::_mark_compacted_messages` (~line 67) is the
  full-fetch flagging path; it stays as-is (source of truth on refetch).

## What to do

1. After `store.record_compaction` succeeds in `_make_compact_fn`
   (or at the call site where the compact tool result is produced),
   publish an event named `compaction_recorded` on the chat's stream
   channel with payload `{"chatId": <id>, "toolCallIds": [<ids
   recorded>]}`.
2. Publish through the shared event bus (same path as `chat_updated`),
   so a second tab receives it even though it did not start the turn.
3. Register `compaction_recorded` wherever the server declares known
   chat-stream event names (check how `message` / `chat_updated` are
   registered for the SSE stream).
4. Publish immediately after the successful `record_compaction` call —
   before any downstream validation of the compact tool result.

## Tests

- Add a Python test (ralphman/tests/test_chat_engine.py or
  test_chat_endpoints.py) that runs a turn containing a compact tool
  call and asserts a `compaction_recorded` event is published with the
  correct `chatId` and `toolCallIds`.
- Run the full Python test suite before completing.

## Definition of done

- The event fires exactly once per successful compaction, with the
  recorded ids in chronological order.
- No behavior change to the stored transcript or the full-fetch
  flagging path.
- Full test suite green; commit with a concise message.
