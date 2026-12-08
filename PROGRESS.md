# Progress

## Iteration 1 — COMPLETE

Goal: add spacing between multiple tool-call bubbles in an assistant message.

### Analysis
- `appendMessage()` in `ralphman/static/js/chat.js` builds an assistant
  wrapper `.chat-message.chat-message-assistant` (plain block container) and
  appends the prose body plus one `.chat-message-collapsible` bubble per
  tool call as direct children.
- `.chat-messages` has `gap: 10px`, but that only applies between top-level
  children of the thread, not inside the wrapper.
- `.chat-message-collapsible` had no margin, so nested bubbles rendered flush.

### Change
- `ralphman/static/css/chat.css`: added a scoped rule
  `.chat-message-assistant .chat-message-collapsible { margin-top: 10px; }`
  with an explanatory comment.

### Acceptance criteria check
- Consecutive tool-call bubbles separated by a consistent 10px gap: yes
  (every nested collapsible gets `margin-top: 10px`).
- Prose body separated from the first tool-call bubble: yes (the first
  collapsible's margin-top creates the gap below the body).
- Top-level message spacing unchanged: yes (rule only matches collapsibles
  nested inside an assistant wrapper; top-level tool bubbles are not
  descendants of `.chat-message-assistant`).
- CSS conventions respected: selector is two levels deep, no `!important`
  (the only occurrence in the file is in a comment stating the rule).

No JS changes were needed; the DOM structure already supports the scoped
selector. No existing tests reference chat.css/chat.js.