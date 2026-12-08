# Progress

## Done
- Added new `:root` variables to `base.css`: `--hover-bg` (#262b34),
  `--selected-bg` (#2b3342), `--selected-border` (#3a4356), `--tool-bg`
  (#23282f), `--assistant-accent` (#d8a53f).
- Replaced all hardcoded color literals:
  - `chat.css`: message background, user bubble bg/border, tool bubble bg (x2).
  - `layout.css`: nav hover bg, nav active bg.
  - `runs.css`: assistant event kind color.
- Verified no color literals remain in chat.css/layout.css/runs.css; only
  `#fff` (forms.css button text) and modal backdrop rgba remain, as allowed.
- Ran `python -m unittest discover -s tests` — 22 tests OK.
- Colors are identical hex values moved into variables, so the rendered UI
  is visually unchanged.

## Goal complete.