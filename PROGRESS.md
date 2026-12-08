# Progress

## Done
- `ralphman/static/js/chat.js`: added `isAtBottom()` (40px threshold) and
  changed `appendMessage()` to only call `scrollToBottom()` when the user is
  already at/near the bottom. `renderMessages()` (open chat, reconnect
  refetch) still always scrolls to the bottom.
- `ralphman/static/js/feeder.js`: `appendLog()` now checks stick-to-bottom
  (same 40px threshold) before pinning the log tail to the bottom.
- Tests added:
  - chat.test.js: pinned-to-bottom follows new messages; scrolled-up view
    keeps its scroll position; opening a chat still scrolls to bottom.
  - feeder.test.js: pinned log tail follows new lines; scrolled-up log
    keeps its scroll position.
- Verified: `node ralphman/tests/run-all.js` — 10/10 test files passed.

## Acceptance criteria status
- [x] At/near bottom: new messages keep the view pinned.
- [x] Scrolled up: new messages do not move the scroll position.
- [x] Opening a chat / reconnect re-render still scrolls to the bottom.
- [x] Feeder log tail uses the same stick-to-bottom rule.