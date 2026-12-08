# Goal

Decouple styling from element IDs in the RalphMan CSS: move all ID-based
CSS rules to classes, keeping IDs as JS hooks only.

## Background (already investigated — do not re-investigate)

`ralphman/static/css/layout.css` styles elements by ID: `#feeder-view`,
`#current-loop-view`, `#settings-view`, `#settings-message`,
`#current-loop-message` (including their `.error` variants). This couples
styling to specific markup and makes it fragile if sections are reordered
or regenerated. The convention to adopt: **IDs = stable JS contract
(`main.js` wires them via `getElementById`), classes = styling contract.**

## Required changes

1. **`ralphman/static/css/layout.css`**
   - Replace the ID selectors with classes, e.g.:
     - `#feeder-view`, `#current-loop-view`, `#settings-view` → a shared
       `.view-single` class (they share `grid-template-columns: 1fr`,
       `height: 100%`, `align-items: stretch`).
     - `#current-loop-message` / `#settings-message` → a shared `.message`
       class with `.message.error` for the error color.
2. **`ralphman/static/index.html`**
   - Add the new classes alongside the existing IDs (do not remove or rename
     any IDs — `main.js` and the modules depend on them).
3. **`ralphman/tests/*.js`**
   - Update any test that asserts on the removed ID selectors, if present.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green.
- No CSS file contains an ID selector (`#...`) for styling purposes.
- All existing IDs in `index.html` are unchanged; `main.js` wiring is
  untouched.
- Visual behavior is unchanged: single-column views and message/error
  styling render identically.
