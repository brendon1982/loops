# Goal

Expose component status in the RalphMan frontend as machine-readable DOM
state: add `data-status` attributes to the feeder and current-loop status
elements, with proper ARIA live-region semantics.

## Background (already investigated — do not re-investigate)

`#feeder-status` and `#current-loop-status` in `ralphman/static/index.html`
carry human-readable text ("Feeder stopped" / "Loop stopped") plus a
`.stopped`/`.running` class, but no machine-readable state. The status text
and class are set in `ralphman/static/js/feeder.js` and
`ralphman/static/js/current-loop.js`. Colors for `.running`/`.stopped` are
defined in `ralphman/static/css/components.css`.

## Required changes

1. **`ralphman/static/index.html`**
   - Add `role="status"` and `aria-live="polite"` to `#feeder-status` and
     `#current-loop-status`.
2. **`ralphman/static/js/feeder.js` and `ralphman/static/js/current-loop.js`**
   - Wherever the status text/class is set today, also set
     `data-status="stopped"` or `data-status="running"` on the element.
3. **`ralphman/static/css/components.css`**
   - Add `[data-status="running"]` / `[data-status="stopped"]` rules
     mirroring the existing `.running` / `.stopped` colors (or switch the
     selectors to the data attributes if the classes are no longer needed).
4. **`ralphman/tests/feeder.test.js` and `ralphman/tests/current-loop.test.js`**
   - Add/extend tests asserting `data-status` matches the displayed state.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green.
- `#feeder-status` and `#current-loop-status` always carry a `data-status`
  attribute matching their displayed state, and have `role="status"` with
  `aria-live="polite"`.
- Status colors render correctly for both states.
