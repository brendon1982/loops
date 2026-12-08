# Goal: Collapse tool-call and tool-result bubbles in the chat UI

## Problem

Every chat turn that uses tools renders a long, noisy thread of bubbles:

- An **assistant bubble** for each tool-call round. These often have empty
  text content (the model calls tools without a preamble), so they render
  as empty bubbles. The stored message does carry `tool_calls`, but
  `ralphman/static/js/chat.js` `appendMessage()` ignores it and renders
  only `message.content || ""`.
- A **tool bubble** for each tool result. These can be very large (full
  command output, whole file contents), pushing the actual assistant
  reply far down the scroll area.

The user wants tool activity to remain **visible** — they want to see which
tools were called and what they returned — but **collapsed by default**:
each tool-call / tool-result bubble should show a one-line summary with an
option to expand and see the full text.

## Current state (from investigation)

- `ralphman/chat_engine.py` `run_chat_turn()` persists every intermediate
  assistant message via `_add("assistant", content, tool_calls=tool_calls)`
  (content may be `""`) and every tool result via
  `_add("tool", result, tool_call_id=call_id)`. The stored messages
  therefore already contain everything needed for a rich UI:
  - assistant messages with `tool_calls` (list of `{id, function:
    {name, arguments}}`),
  - tool messages with `tool_call_id` and the full result text.
- `ralphman/chats.py` `add_message()` / `list_messages()` persist and
  return these fields (verify `tool_calls` / `tool_call_id` survive the
  SQLite round-trip; if they are dropped, that must be fixed first).
- The frontend `ralphman/static/js/chat.js` `appendMessage()` renders
  every message uniformly: a role label plus `body.textContent =
  message.content || ""`. It has no notion of tool calls, tool results,
  or collapsing.
- `ralphman/static/js/runs.js` (the loop-run view) already parses
  `event.tool_calls` and could serve as a reference for how tool calls
  are presented elsewhere.
- Styles live in `ralphman/static/css/`; bubbles use the
  `chat-message chat-message-<role>` classes.

## Design decisions (agreed with the user — do not relitigate)

1. **Keep the bubbles.** Do not hide or skip tool-call / tool-result
   messages. The user explicitly wants to see what tools are being called
   and their results.
2. **Collapsed by default.** Each tool-call bubble and each tool-result
   bubble shows a **one-line summary** with an affordance (click /
   button) to expand it and reveal the full text.
3. **Applies to both tool calls and tool results.** Regular assistant
   text replies and user messages are rendered exactly as today — full
   text, no collapsing.
4. **Frontend-only change** is the expected scope. The data is already
   stored; no engine or API changes should be needed unless investigation
   shows `tool_calls` / `tool_call_id` are not persisted or not returned
   by the API (in which case the minimal persistence/API fix is in
   scope).

## Suggested one-line summaries

- **Tool call:** `🔧 run_command` — plus a short hint of the arguments,
  e.g. the command string for `run_command`, the path for
  `read_file` / `write_file` / `edit_file`. Truncate the hint to fit one
  line. If the assistant message also has non-empty text content, that
  text may be shown as-is above/beside the collapsed call line (the
  collapsing requirement is about the tool-call payload, not the prose).
- **Tool result:** first line (or first N characters) of the result,
  e.g. `✓ run_command → exit 0 (142 lines)` or a truncated preview of the
  output. Keep it to one line.
- Multiple tool calls in one assistant message: one summary line per call
  within the same bubble, or one bubble per call — implementer's choice,
  but each call must be individually identifiable.

## Work to do

### 1. Verify data availability

- Confirm `tool_calls` and `tool_call_id` are stored and returned by
  `GET /api/chats/<id>` and included in `message` SSE events. Fix
  `ralphman/chats.py` / `ralphman/server.py` minimally if not.

### 2. Frontend rendering (`ralphman/static/js/chat.js`)

- Extend `appendMessage()` to detect:
  - assistant messages with `tool_calls` → render a collapsed tool-call
    bubble (summary line + expand toggle + hidden full payload, e.g.
    pretty-printed JSON of name + arguments),
  - tool messages (`role === "tool"`) → render a collapsed tool-result
    bubble (summary line + expand toggle + hidden full result text).
- Add the expand/collapse toggle (click on the bubble or a small
  "expand" control). Expanded state is per-message and need not persist
  across reloads (nice-to-have: persist in `sessionStorage`).
- Keep the existing `seq` de-duplication and live-SSE append path
  working for the new bubble types.

### 3. Styling (`ralphman/static/css/`)

- Add styles for the collapsed tool bubbles: visually distinct from
  normal bubbles (e.g. muted/monospace), single-line with ellipsis
  overflow when collapsed, scrollable/preformatted when expanded.

### 4. Tests

- Frontend: if there is existing JS test infrastructure, add tests for
  the new rendering branches; otherwise add/extend Python tests only for
  any persistence/API changes made in step 1.
- Manual check: send a chat message that triggers at least one tool call
  and confirm the thread shows collapsed one-line bubbles that expand
  correctly, and that a normal text-only turn is unchanged.

## Acceptance criteria

- [ ] Tool-call messages render as a one-line summary (tool name + short
      argument hint), not an empty bubble.
- [ ] Tool-result messages render as a one-line summary, not the full
      output.
- [ ] Clicking a collapsed bubble expands it to show the full tool-call
      arguments / full tool result; clicking again collapses it.
- [ ] User messages and plain assistant text replies are unchanged.
- [ ] Live SSE rendering and history reload (reconnect / chat switch)
      both render the collapsed bubbles correctly.
- [ ] Existing tests pass; new tests cover any changed code paths.
