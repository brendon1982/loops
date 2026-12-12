# Goal 69: Mark compacted bubbles in place on the client

Depends on goal 68 (the `compaction_recorded` event). Bug context:
after the compact tool runs, tool-result bubbles in the currently-open
chat do not show the "compacted" marker until the user switches away
and back, because the flag is only applied on full chat fetches while
live SSE `message` events carry raw stored messages. This goal is the
client half: handle the new event and update the existing bubbles in
place — no full re-render.

## Budget

Maximum 10 iterations, 50 steps per iteration. This is a small,
well-scoped change; do not spend iterations beyond the steps below.

## Current behavior (read this first)

- `ralphman/static/js/events.js` — owns the SSE stream; `KNOWN_EVENTS`
  lists the chat-stream event types. On (re)connect it refetches the
  chat and dispatches a `reconnect` event.
- `ralphman/static/js/chat-stream.js` — `wireStream()` subscribes to
  stream events; every `message` event is appended via `appendMessage`
  (deduped by seq). The `reconnect` handler calls `renderMessages`
  (full rebuild).
- `ralphman/static/js/chat-messages.js` — `appendMessage` renders tool
  results as collapsible bubbles; when `message.compacted` is true it
  adds the class `chat-message-compacted` and appends a
  `chat-message-compacted-marker` div with text "compacted"
  (~lines 121-130). `renderMessages` clears the thread and re-appends
  everything (full rebuild, resets the seq tracker).
- `ralphman/static/css/chat.css` (~line 179) styles the marker.

## What to do

1. Add `compaction_recorded` to `KNOWN_EVENTS` in events.js.
2. Subscribe in `chat-stream.js::wireStream`: guard on
   `state.selected === payload.chatId`.
3. For each `toolCallId` in the payload, find the corresponding
   rendered bubble and apply the same DOM treatment as the full-fetch
   path in chat-messages.js (~lines 121-130): add class
   `chat-message-compacted`, append a `chat-message-compacted-marker`
   div with text "compacted". Idempotent: never add a second marker.
4. You need a tool_call_id -> DOM node mapping. Check how
   `appendMessage`/`buildCollapsibleBubble` build tool bubbles; if the
   node carries no identifying data, add a `data-tool-call-id`
   attribute when rendering tool messages.
5. Also update the local message cache (the messages array backing the
   open chat) by setting `compacted = true` on the matching messages,
   so a later full re-render (reconnect / reconcile / chat open)
   renders them consistently.
6. Do NOT call `renderMessages` for this event — the whole point is
   in-place updating without the clear-and-rebuild churn.

## Tests

- Extend `ralphman/tests/chat.test.js` (see the existing compacted-
  marker test at ~line 907) with a case that dispatches a
  `compaction_recorded` event and asserts: the marker appears on the
  right bubble exactly once, and the local cache is updated.
- Run the JS test suite before completing.

## Definition of done

- Markers appear live on the open chat the moment the event arrives.
- No full re-render is triggered by the event; no duplicate markers on
  repeated delivery.
- Full test suite green; commit with a concise message.
