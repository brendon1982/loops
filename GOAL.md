# Goal

Give button clusters explicit gap styling instead of relying on HTML
whitespace.

The goals editor header (name input + Save/Delete/Close), feeder controls
(status badge + Start/Stop) and settings controls (note + Save/Reset) are
plain `<div>`s relying on HTML whitespace for spacing. It "works" but is
fragile and inconsistent with the `gap`-based spacing used elsewhere in the
app.

## Acceptance criteria
- Each button cluster uses flexbox with an explicit `gap` (or equivalent)
  so spacing does not depend on source whitespace.
- Clusters wrap gracefully on narrow viewports.
- Visual spacing is consistent across the goals editor, feeder and
  settings headers.