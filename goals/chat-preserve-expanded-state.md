# Goal

Preserve expanded tool-call / tool-result bubbles across a reconnect
re-render in the chat view.

In `ralphman/static/js/chat.js`, `renderMessages()` rebuilds the whole
thread (`el.chatMessages.innerHTML = ""` then `appendMessage()` for each
message). Every collapsible bubble is created with its detail body
`hidden = true`, so any tool bubbles the user had expanded collapse when a
`reconnect` event triggers a full re-render (SSE reconnect refetch).

## Acceptance criteria
- Tool-call / tool-result bubbles that the user expanded remain expanded
  after a reconnect re-render of the same chat.
- Expansion state is tracked per message (e.g. by seq) and does not leak
  across chats or across a fresh chat open.
- A full re-render for a newly opened chat still starts with all bubbles
  collapsed.