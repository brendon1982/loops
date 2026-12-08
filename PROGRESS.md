# Progress

## Done
- Styled settings form inputs (`.settings-form input[type="text"]`,
  `input[type="number"]`, and `textarea`) in `ralphman/static/css/forms.css`
  with the dark theme palette: `background: var(--bg)`, `color: var(--text)`,
  `border: 1px solid var(--border)`, `border-radius: 6px`, padding matching
  `.goal-name`.
- Added focus styling (`outline: none; border-color: var(--accent)`) for those
  inputs, consistent with `.chat-composer textarea:focus`.
- Styled the event filter input (`.events-header .event-filter`) in
  `ralphman/static/css/runs.css` (its owning component file) with the same
  palette and focus styling.
- Verified `--bg`, `--text`, `--border`, `--accent` are defined in
  `ralphman/static/css/base.css`.

All acceptance criteria met.