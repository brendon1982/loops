# Progress

## Goal
Clear the "Thinking..." composer line when a chat turn finishes (see GOAL.md).

## Done
- Edited `ralphman/static/js/chat.js` terminal-event handler:
  - `turn_completed` now calls `setMessage("")` (clears "Thinking...").
  - `turn_cancelled` shows "Turn stopped." then clears it via a 3000 ms
    `setTimeout` guarded by `state.selected === payload.chatId &&
    !state.turnRunning`.
  - `turn_error` unchanged (stays visible until next user action).
- Updated `ralphman/tests/chat.test.js`:
  - "turn lifecycle events..." test waits 3100 ms after `turn_cancelled`
    and expects the line to be empty.
  - Added "clears the thinking indicator when the turn completes".
  - Added "keeps turn_error messages visible until the next user action".
- Root cause of the failing test found: `ralphman/tests/load.js` stubbed
  `setTimeout` to run the callback **synchronously**, so the 3 s clear
  fired immediately inside the vm context. Fixed load.js to use real
  timers (`setTimeout: (fn, ms) => setTimeout(fn, ms)` and matching
  `clearTimeout`).

## Verification
- `node ralphman/tests/chat.test.js`: 40 passed, 0 failed.
- `node ralphman/tests/run-all.js`: 10/10 test files passed.
- `python -m unittest discover -s tests` (in ralphman/): 153 tests OK.

## Status
Goal fully achieved and verified. Ready to commit.