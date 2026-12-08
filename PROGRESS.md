# Progress

## Done
- `view-chat.html`: `btn-delete-chat` ships with the `disabled` attribute
  (initial state: no chat selected).
- `main.js`: `btnDeleteChat` is in the `el` map.
- `chat.js`: `syncPanels()` (single source of truth for panel state, called
  from `refresh()`, `open()`, and `remove()`) sets
  `el.btnDeleteChat.disabled = !state.selected`, mirroring the
  `setTurnRunning`/`btn-send-chat` pattern.
- Disabled styling comes from the existing `button:disabled` rule in
  `forms.css` (`opacity: 0.5; cursor: default;`).
- Tests: `chat.test.js` covers disabled with no selection, enabled on open,
  and disabled again after delete.

## Verification (this iteration)
- Ran the full JS suite: `node ralphman/tests/run-all.js` — 10/10 test
  files passed (18/18 in the last file; chat tests all green).

## Acceptance criteria
- [x] Disabled whenever `state.selected` is null.
- [x] Enabled when a chat is opened; disabled again when selection clears.
- [x] Styling matches existing `button:disabled` rule.