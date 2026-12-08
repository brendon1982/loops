# Progress

## Done
- `view-chat.html`: `btn-delete-chat` now ships with the `disabled` attribute
  (initial state: no chat selected).
- `main.js`: added `btnDeleteChat` to the `el` map.
- `chat.js`: `syncPanels()` (the single source of truth for panel state,
  called from `refresh()`, `open()`, and `remove()`) now sets
  `el.btnDeleteChat.disabled = !state.selected`, mirroring the
  `setTurnRunning`/`btn-send-chat` pattern.
- Disabled styling comes free from the existing `button:disabled` rule in
  `forms.css` (`opacity: 0.5; cursor: default;`).
- Tests: added `btnDeleteChat` to the test harness `el` map and two new
  tests in `chat.test.js` (disabled with no selection; enabled on open;
  disabled again after delete). Full JS suite: 10/10 files pass.

## Acceptance criteria
- [x] Disabled whenever `state.selected` is null.
- [x] Enabled when a chat is opened; disabled again when selection clears.
- [x] Styling matches existing `button:disabled` rule.