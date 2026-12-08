# Progress

## Iteration 1

- Inspected `ralphman/static/js/chat.js`: the stick-to-bottom fix is already
  in place in `appendMessage()` (~lines 263-270) — `const stick = isAtBottom()`
  is captured **before** `el.chatMessages.appendChild(div)`, then
  `if (stick) scrollToBottom()` runs after. Matches the feeder's pattern.
- Ran the full JS suite: `cd ralphman && node tests/run-all.js` →
  **10/10 test files passed**, including the chat regression tests
  ("keeps the view pinned to the bottom while at the bottom", "does not move
  the scroll position when the user scrolled up", the ordering regression
  test, and "scrolls to the bottom when opening a chat even if scrolled up").
- `renderMessages()` still calls `scrollToBottom()` unconditionally on
  open/re-render (line 375) — unchanged, as required.

All acceptance criteria verified. Committed.