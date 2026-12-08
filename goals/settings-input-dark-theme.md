# Goal

Style the settings form inputs and the event filter input for the dark
theme.

`.goal-name` and `.chat-composer textarea` in `ralphman/static/css/forms.css`
get explicit dark backgrounds, but the settings form inputs
(`ralphman/static/partials/view-settings.html`) and the event filter input
(`ralphman/static/partials/view-logs.html`) have no background/color
styling, so they render as browser-default white boxes against the dark UI.

## Acceptance criteria
- All text, number and search inputs in the settings form use the dark
  theme palette (`--bg` background, `--text` color, `--border` border)
  consistent with `.goal-name` and the chat composer textarea.
- The event filter input in the Logs view matches the same styling.
- Focus styling is consistent with the existing inputs (accent border or
  outline).