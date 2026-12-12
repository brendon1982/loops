# Goal 69: Mark compacted bubbles in place on the client — COMPLETE

## Changes

- `ralphman/static/js/events.js` — `compaction_recorded` already in
  `KNOWN_EVENTS` (done in a prior iteration).
- `ralphman/static/js/chat-messages.js`:
  - New `markCompacted(div)` helper: adds `chat-message-compacted` +
    appends the `chat-message-compacted-marker` div; idempotent (never
    adds a second marker). `buildMessageNode`'s tool branch now uses it.
  - Tool bubbles carry `dataset.toolCallId` (the tool_call_id) so the
    handler can find them in place.
  - New exported `markCompactedToolCalls(toolCallIds)`: sets
    `compacted = true` on matching messages in `state.allMessages`
    (local cache) and applies the marker DOM treatment to the rendered
    bubbles. No re-render.
- `ralphman/static/js/chat.js` — passes `markCompactedToolCalls`
  through to the stream module's callbacks.
- `ralphman/static/js/chat-stream.js` — subscribes to
  `compaction_recorded`, guards on `state.selected === payload.chatId`,
  calls `markCompactedToolCalls(payload.toolCallIds)`. No
  `renderMessages` call.

## Tests

- `ralphman/tests/chat.test.js`: new test
  "marks compacted tool results in place on compaction_recorded" —
  asserts the marker appears on the right bubble exactly once, the
  local cache (`state.allMessages`) is updated, repeated delivery adds
  no duplicate marker, and other chats' events are ignored.
- JS suite: 18/18 files passed, 0 failed.

## Notes

- The DOM shim's `querySelector` only supports tag selectors, so the
  lookup iterates `el.chatMessages.children` by `dataset.toolCallId`
  (matches the existing `dataset.runId` pattern in runs.js).