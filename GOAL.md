# Goal

Add spacing between multiple tool calls in an assistant message in the chat view.

In `ralphman/static/js/chat.js` `appendMessage()`, when an assistant message
carries `tool_calls`, each collapsible bubble is appended as a child of the
wrapper `.chat-message.chat-message-assistant` div. The wrapper is a plain
block container with no flex/gap, and `.chat-message-collapsible` in
`ralphman/static/css/chat.css` has no margin, so consecutive tool-call
bubbles (and the prose body above them) render flush against each other.
The 10px `gap` on `.chat-messages` only applies between top-level children.

## Acceptance criteria
- Consecutive tool-call bubbles within a single assistant message are
  visually separated by a consistent gap.
- The prose body of an assistant message is also separated from the first
  tool-call bubble below it.
- The fix does not change spacing between top-level messages in the thread.
- Existing CSS conventions are respected (selectors no deeper than two
  levels, no `!important`).