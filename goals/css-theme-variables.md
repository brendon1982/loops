# Goal

Replace hardcoded colors in the CSS with theme variables.

`ralphman/static/css/chat.css` and `ralphman/static/css/layout.css` repeat
hardcoded color literals (`#262b34`, `#2b3342`, `#23282f`, `#3a4356`,
`#d8a53f` in `runs.css`) instead of using the `:root` CSS variables
defined in `ralphman/static/css/base.css` (`--bg`, `--panel`, `--border`,
`--text`, `--muted`, `--accent`, `--danger`, `--ok`).

## Acceptance criteria
- New CSS variables are added to `:root` in `base.css` for the repeated
  surface/hover/selected colors (e.g. hover background, selected
  background, tool bubble background, assistant event accent).
- All hardcoded color literals in `chat.css`, `layout.css` and `runs.css`
  are replaced with the variables; no color literals remain except
  `#fff` button text and the modal backdrop rgba.
- The rendered UI is visually identical (same colors) before and after.