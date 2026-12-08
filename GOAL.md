# Goal

Clear the "Thinking..." composer line when a chat turn finishes.

In `ralphman/static/js/chat.js`, `send()` sets `setMessage("Thinking...")`.
The `turn_completed` handler calls `setTurnRunning(false)` and `refresh()`
but never `setMessage("")`, and `syncPanels()` only clears the line when no
chat is selected. As a result "Thinking..." stays under the composer
indefinitely after a successful turn. The same applies to the "Turn
stopped." line after `turn_cancelled`, which persists until the next send.

## Acceptance criteria
- After `turn_completed`, the composer message line is cleared.
- After `turn_cancelled`, the "Turn stopped." line is cleared (either
  immediately or after a short delay, consistently).
- `turn_error` messages remain visible until the next user action.
- The "Thinking..." indicator still shows while a turn is running.