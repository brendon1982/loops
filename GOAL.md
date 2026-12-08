# Goal

Harden the JS test harness so the stick-to-bottom bug class in the chat
view is actually caught by tests.

## Problem

The existing tests for stick-to-bottom scrolling cannot catch the ordering
bug fixed in `goals/chat-stick-to-bottom-fix.md`:

- `ralphman/tests/harness.js`'s `FakeElement` has plain `scrollTop` /
  `scrollHeight` fields, and `appendChild` does not grow `scrollHeight`.
  The "keeps the view pinned to the bottom" test manually sets
  `scrollHeight = 300` and emits a message; since the fake DOM's
  `scrollHeight` never changes on append, the post-append check still sees
  distance 0 and passes — in a real browser it would not.

## Fix

1. **Simulate content growth on append**: make `appendChild` on a scroll
   container grow `scrollHeight` (or, more simply, have the stick-to-bottom
   tests bump `area.scrollHeight` by the incoming message's height before
   emitting the event, mirroring what a real browser does).
2. **Add a regression test**: user is exactly at the bottom and a tall
   message arrives — the view must follow to the bottom. This test must
   fail against the pre-fix `chat.js` ordering.

## Acceptance criteria

- A test exists that fails if `appendMessage()` checks stickiness after
  appending instead of before.
- The full JS test suite passes.
