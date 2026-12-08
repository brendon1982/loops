# Progress

## Iteration 1 — COMPLETE

### Data availability (step 1) — verified, no backend changes needed
- `ralphman/chats.py` persists `tool_calls` (JSON) and `tool_call_id`;
  `_message_from_row()` returns them; round-trip covered by
  `test_chats.py::test_tool_calls_round_trip`.
- `ralphman/server.py` `get_chat` returns `list_messages()` output, so
  `GET /api/chats/<id>` includes the fields.
- `ralphman/chat_engine.py` `_add()` emits `message` SSE events with
  `dict(message, chatId=...)`, so live events carry the fields too.

### Frontend (`ralphman/static/js/chat.js`)
- `appendMessage()` now branches:
  - assistant message with non-empty `tool_calls` → wrapper bubble with
    the role label, prose content (if any) rendered as-is, plus one
    collapsed bubble per call: summary `🔧 <name> — <hint>` (command for
    `run_command`, path for file tools, compact JSON otherwise, truncated
    to 120 chars) + hidden `<pre>` with pretty-printed JSON payload.
  - `role === "tool"` → collapsed bubble: summary `✓ <first line> (N
    lines)` + hidden full result text.
  - everything else unchanged (user / plain assistant).
- Toggle: summary is a real `<button>` (keyboard-accessible,
  `aria-expanded`); clicking the summary or the bubble toggles the hidden
  detail; Enter/Space on the summary also toggles.
- Seq de-duplication and live-SSE append path unchanged and covered by
  tests.

### Styling (`ralphman/static/css/chat.css`)
- `.chat-message-collapsible`: muted, full-width, compact.
- `.chat-message-summary`: monospace, single line with ellipsis overflow,
  pointer cursor, hover/focus states.
- `.chat-message-detail`: scrollable (max-height 300px), pre-wrap.

### Tests
- `ralphman/tests/chat.test.js`: 3 new tests — history rendering of
  collapsed tool bubbles (summary + hidden detail, plain replies
  unchanged), expand/collapse on click (summary button and bubble body),
  live SSE rendering with seq dedupe.
- `ralphman/tests/harness.js`: added `insertBefore` to FakeElement.
- Verified: `node run-all.js` → 11/11 files pass; `python -m unittest
  discover` → ralphman 146 OK, root 22 OK.

### Not done (optional nice-to-have)
- sessionStorage persistence of expanded state (explicitly optional in
  GOAL.md).
- Manual browser check (no browser available in this environment; the
  DOM-level tests exercise the same code paths).