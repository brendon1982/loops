# Progress

## Done
- Fixed repeated "tool call" role label in `ralphman/static/js/chat.js`:
  - `buildCollapsibleBubble()` now treats `roleLabel` as optional; when
    `null`, no `.chat-message-role` div is added to the bubble.
  - The assistant-with-tool-calls branch in `appendMessage()` passes
    `null` for inner bubbles, so the wrapper's "assistant" label is the
    only role label shown. Comments updated to match the intent.
  - Standalone tool-result bubbles still pass "tool result" and keep
    their label; the wrapper "assistant" label behaviour is unchanged.
- Added test "labels an assistant message with multiple tool calls only
  once" in `ralphman/tests/chat.test.js` covering all three acceptance
  criteria.

## Verification
- `node chat.test.js`: 32 passed, 0 failed.
- Full JS suite (`ralphman/tests/*.test.js`): all suites pass.

## Status
Goal achieved and verified. Committed.
