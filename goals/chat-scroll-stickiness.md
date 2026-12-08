# Goal

Make chat auto-scroll stick to the bottom only when the user is already at
the bottom, so reading history during a streaming turn is not interrupted.

In `ralphman/static/js/chat.js`, `scrollToBottom()` runs on every appended
message and every `renderMessages()`. If the user scrolls up to read
history while a turn is streaming, the view yanks them back to the bottom.
The same pattern exists in `ralphman/static/js/feeder.js` `appendLog()`.

## Acceptance criteria
- When the user is scrolled to (or near) the bottom, new messages keep the
  view pinned to the bottom.
- When the user has scrolled up, new messages do not move the scroll
  position.
- Opening a chat or reconnecting still scrolls to the bottom.
- The feeder log tail behaves consistently (same stick-to-bottom rule).