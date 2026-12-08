# Goal

Stop repeating the "tool call" role label for every collapsible bubble
inside an assistant message that carries multiple tool calls.

In `ralphman/static/js/chat.js`, `buildCollapsibleBubble()` adds its own
`.chat-message-role` div reading "tool call" to each bubble. When an
assistant message has three tool calls, the label appears three times, plus
the wrapper's "assistant" label. The code comment in `appendMessage()` says
the wrapper carries the role label and the bubbles are nested inside it —
the nesting/labeling does not match that intent.

## Acceptance criteria
- An assistant message with multiple tool calls shows the "tool call" label
  at most once (or not at all on the inner bubbles), not once per bubble.
- Standalone tool-result bubbles still show their "tool result" label.
- The wrapper's "assistant" label behaviour is unchanged.