# Goal

Visually distinguish duplicate tool-call warning/blocked lines in the chat
composer message line.

In `ralphman/static/js/chat.js`, the `duplicate_warning` and
`duplicate_blocked` stream handlers call `setMessage()` without the error
flag, so they render in the same muted gray as informational text. They
also overwrite the "Thinking..." line while the turn is still running.

## Acceptance criteria
- Duplicate warning/blocked lines are visually distinct from plain
  informational messages (e.g. warning or error colour).
- The distinction survives a subsequent `setMessage()` call correctly
  (no stale error class left behind).
- The lines still appear while the turn is running.