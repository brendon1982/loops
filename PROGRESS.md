# Progress

## Done

- `ralphman/static/js/nav.js`:
  - `show(view)` now sets `location.hash` to the view name, sets
    `data-active-view` on `document.body`, and toggles `aria-current="page"`
    on the active nav button (removed from the others). `.active` class kept.
  - Added `viewFromHash()` which returns the view named by the URL hash or
    `null` for empty/unknown hashes.
- `ralphman/static/js/main.js`: boot now calls
  `nav.show(nav.viewFromHash() || "goals")` for deep-link support.
- `ralphman/tests/harness.js`: added `getAttribute`/`removeAttribute` to
  `FakeElement` and exposed `body` on the fake DOM.
- `ralphman/tests/load.js`: added a fake `location: { hash: "" }` to the VM
  context so nav.js can sync the view to the URL hash in tests.
- `ralphman/tests/nav.test.js`: added tests for hash sync,
  `data-active-view`, `aria-current` (exactly one button), initial load with
  a known hash, and unknown-hash fallback to goals.

## Verification

- `cd ralphman && node tests/run-all.js` → 9/9 test files passed, 0 failed.
- `node tests/nav.test.js` → 11 passed, 0 failed.

Goal fully achieved.