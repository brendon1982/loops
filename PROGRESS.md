# Progress

## Iteration 1 — goal implemented, verification pending

### Done

- **`ralphman/static/js/dom.js`** created (~90 lines, under the 150-line cap).
  Exposes three globals: `h(tag, props, ...children)`, `renderList(container,
  items, keyFn, buildItem)`, `clear(container)`. Design note documented at the
  top of the file: `buildItem(item)` returns `{ key, node, update(item) }`;
  first render calls `buildItem`, later renders call `update` on the existing
  entry so node identity is preserved. Keys are stashed on nodes as
  `_domKey`/`_domData`/`_domUpdate`; reconciliation is a keyed move-to-anchor
  pass with stale removal.
- **`ralphman/static/partials/foot.html`**: `js/dom.js` script tag added right
  after `js/api.js`, before all modules.
- **`ralphman/tests/harness.js`** extended (minimal, in-style):
  - `insertBefore` now detaches a child from its previous parent (real-browser
    move semantics — needed by renderList reordering).
  - Added `removeChild`, `firstChild`, `nextSibling` on FakeElement.
  - Added `document.createTextNode` (FakeElement with `#text` tag).
- **`ralphman/tests/load.js`**: loads `dom.js` and exports `h`, `renderList`,
  `clear` via `__exports`.
- **`ralphman/tests/dom.test.js`** created: 15 tests covering `h()` (class,
  text, hidden, dataset, on, arbitrary props, mixed node+string children,
  no-props case), `renderList` (first render, reuse with node-identity
  assertions, append, remove, reorder, empty list, empty first render), and
  `clear()`. All 15 pass.

### Verification so far

- `node ralphman/tests/dom.test.js` → 15 passed, 0 failed.
- `node ralphman/tests/run-all.js` → 12/12 test files passed (harness changes
  broke nothing).
- `python run_tests.py` → exit code 0 (full suite incl. Python tests passed;
  the summary table wasn't visually inspected but the exit code confirms PASS).

### Gotchas found

- The harness's minimal HTML parser only supports **double-quoted** attribute
  values; single quotes silently break parsing.
- `buildDom` registers ids only for elements inside a `<body>` tag.

## Iteration 2 — verified and committed

### Verification (final)

- `python run_tests.py` → exit code 0; summary table shows PASS for every
  module (60 PASS lines, no FAIL). One earlier run reported a flaky
  `test_board_sse` failure; re-runs pass consistently.
- `node ralphman/tests/run-all.js` → 12/12 test files passed, 43 passed / 0
  failed (includes `dom.test.js`).
- `dom.js` is 87 lines (under the 150-line cap); `foot.html` loads it right
  after `api.js`.

### Done

- All changes committed with a descriptive message. Goal complete.