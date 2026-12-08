# Goal

Disable the "Delete Chat" button when no chat is selected.

In `ralphman/static/partials/view-chat.html`, `btn-delete-chat` is always
enabled; clicking it with no chat selected is a silent no-op. The Send
button already follows the disabled-when-inapplicable pattern
(`setTurnRunning` disables `btn-send-chat`), so the pattern exists.

## Acceptance criteria
- "Delete Chat" is disabled whenever `state.selected` is null.
- It becomes enabled when a chat is opened and disabled again when the
  selection is cleared (chat deleted or panel reset).
- The disabled styling matches the existing `button:disabled` rule.