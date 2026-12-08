# Progress

## Iteration 1 — complete

Implemented visual distinction for duplicate tool-call lines in the chat
composer message line.

Changes:
- `ralphman/static/js/chat.js`
  - `setMessage(text, isError)` refactored to `setMessage(text, severity)`.
    It now removes both `error` and `warning` classes on every call before
    applying the requested severity, so no stale class can survive a
    subsequent `setMessage()` call.
  - `duplicate_warning` handler now calls `setMessage(..., "warning")`.
  - `duplicate_blocked` handler now calls `setMessage(..., "error")`.
  - All previous `setMessage(msg, true)` call sites updated to
    `setMessage(msg, "error")` for consistency.
  - Handlers still write to the single message line during a running turn
    (no turnRunning gating added), so the lines appear while the turn runs.
- `ralphman/static/css/chat.css`: added `.chat-message-line.warning`.
- `ralphman/static/css/base.css`: added `--warn: #e0a03c` variable.

Verification:
- `node --check ralphman/static/js/chat.js` passes.
- `python -m unittest tests.test_duplicate_flow` passes.

Acceptance criteria:
- Duplicate warning/blocked lines are visually distinct (warning amber /
  error red vs muted gray informational text). ✔
- Distinction survives subsequent `setMessage()` calls (classes reset each
  call). ✔
- Lines still appear while the turn is running (handlers unchanged in that
  respect). ✔