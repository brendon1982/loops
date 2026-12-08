# Goal

Fix the stick-to-bottom scrolling in the chat view so that a view already
pinned to the bottom keeps following new messages during a streaming turn.

## Problem

Commit `dde19cd` ("Stick-to-bottom scrolling for chat and feeder log") added
stick-to-bottom logic to `ralphman/static/js/chat.js`, but the "am I at the
bottom?" check runs **after** the DOM mutation in `appendMessage()`
(~line 266):

```js
el.chatMessages.appendChild(div);
if (isAtBottom()) scrollToBottom();
```

Appending the message first increases `scrollHeight` by the message's height.
For any message taller than `BOTTOM_THRESHOLD` (40px) — assistant replies,
tool bubbles — the distance from the bottom now exceeds the threshold, so
`isAtBottom()` returns false and `scrollToBottom()` never runs. A view that
was pinned to the bottom silently unpins itself on the first tall message,
while short messages still appear to follow, making the behaviour look
erratic.

The feeder log got the order right: `feeder.js` `appendLog()` computes
`atBottom` **before** `node.textContent += text`. Only `chat.js` has the
check in the wrong place.

## Fix

In `appendMessage()`, capture the stickiness **before** mutating the DOM:

```js
// Decide whether to follow *before* appending: the new message's own
// height would otherwise push the distance-from-bottom past the
// threshold and unpin a view that was already at the bottom.
const stick = isAtBottom();
el.chatMessages.appendChild(div);
if (stick) scrollToBottom();
```

This is a one-line reorder and matches the feeder's existing pattern.

## Acceptance criteria

- A chat view scrolled to the bottom stays pinned to the bottom when new
  messages arrive, regardless of message height.
- A chat view scrolled up is not interrupted by incoming messages (the
  existing "does not move the scroll position when the user scrolled up"
  behaviour is preserved).
- Opening a chat and reconnect re-renders still always land at the bottom
  (`renderMessages()` unchanged).
- The existing chat and feeder test suites still pass.
