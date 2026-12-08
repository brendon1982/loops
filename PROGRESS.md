# Progress

## Iteration summary

The goal was already implemented and committed in `5c1a683`
("Show tool-call role label once per assistant message, not per bubble").
This iteration verified the implementation against the acceptance criteria.

## Verification

- `buildCollapsibleBubble()` now takes an optional `roleLabel`; when
  `null`, no `.chat-message-role` div is added to the bubble.
- In `appendMessage()`, the assistant-with-tool-calls branch passes
  `null` as the role label for each inner collapsible bubble, so the
  "tool call" label is not repeated per bubble. The wrapper still gets
  its single "assistant" role label.
- Standalone tool-result bubbles still pass `"tool result"` and show
  their label.
- Test `ralphman/tests/chat.test.js` — "labels an assistant message with
  multiple tool calls only once" — covers all three acceptance criteria.
- Ran `node run-all.js` in `ralphman/tests`: 10/10 test files passed,
  0 failures.

## Acceptance criteria status

- [x] Assistant message with multiple tool calls shows the "tool call"
  label at most once (inner bubbles carry no label at all).
- [x] Standalone tool-result bubbles still show their "tool result" label.
- [x] The wrapper's "assistant" label behaviour is unchanged.