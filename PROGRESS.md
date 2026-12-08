# Progress

## Goal
Preserve expanded tool-call / tool-result bubbles across a reconnect
re-render in the chat view.

## Status: COMPLETE

## Changes
- `ralphman/static/js/chat.js`:
  - Added `state.expandedSeqs` (a Set of message seqs the user expanded).
  - `buildCollapsibleBubble()` now restores `body.hidden` /
    `aria-expanded` from `state.expandedSeqs` when the message has a seq,
    and the toggle handler records/unrecords the seq on expand/collapse.
  - `open()` clears `expandedSeqs` so a freshly opened chat always starts
    with all bubbles collapsed (no leak across chats or re-opens).
  - `syncPanels()` (no chat selected) also clears `expandedSeqs`.
- `ralphman/tests/chat.test.js`: added three tests:
  - expanded bubbles stay expanded (and aria-expanded="true") across a
    reconnect re-render;
  - collapsing an expanded bubble is remembered across a reconnect;
  - switching chats starts with all bubbles collapsed even when seqs match.

## Verification
- `node ralphman/tests/chat.test.js` -> 35 passed, 0 failed.
- `node ralphman/tests/run-all.js` -> 10/10 test files passed.