# Progress

Goal: Disable the "Delete Chat" button when no chat is selected.

## Status: implemented and verified

- `ralphman/static/partials/view-chat.html`: `btn-delete-chat` starts with
  the `disabled` attribute (initial state: no chat selected).
- `ralphman/static/js/chat.js` `syncPanels()`: sets
  `el.btnDeleteChat.disabled = !state.selected` on every panel sync, so the
  button is disabled whenever `state.selected` is null, enabled when a chat
  is opened, and disabled again when the selection is cleared (chat deleted
  or panel reset). `syncPanels()` is called from `refresh()`, chat open, and
  delete flows.
- Disabled styling comes from the existing global rule
  `button:disabled { opacity: 0.5; cursor: default; }` in
  `ralphman/static/css/forms.css` — no new CSS needed.

## Verification

- `node ralphman/tests/run-all.js`: 10/10 test files passed.
- `ralphman/tests/chat.test.js` covers the acceptance criteria directly:
  disabled initially, enabled when a chat is opened, disabled again after
  the open chat is deleted.