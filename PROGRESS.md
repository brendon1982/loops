# Progress

## Goal 37: One-line description under every settings field — DONE

- Added a `<small class="hint">` element after every field in
  `ralphman/static/partials/view-settings.html` (22 fields + the review
  pipeline editor). Wording derived from `ralphman/settings.py` comments
  and `investigations/settings-screen-and-loop-settings-flow.md`.
- Styled `.hint` in `ralphman/static/css/forms.css`: muted colour,
  0.75rem text, `grid-column: 1 / -1` so it spans the full row of the
  two-column section grid.
- Added test "every field has a one-line hint with non-empty text" in
  `ralphman/tests/settings.test.js`: for each of the 22 field ids, the
  sibling immediately after the field is a `.hint` element with
  non-empty single-line text.
- Verified: `node run-all.js` in ralphman/tests → 12/12 files pass
  (settings: 48 passed, 0 failed). Full suite `python run_tests.py`
  exits 0 with all suites passing.
