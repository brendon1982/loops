# Progress

## Done

- Replaced the clipped `outline`-based styling in `ralphman/static/css/lists.css`
  with inset `box-shadow`:
  - `.item-list li.selected` → `box-shadow: inset 0 0 0 1px var(--accent)`
    (outline removed).
  - `.item-list li .item-button:focus-visible` →
    `box-shadow: inset 0 0 0 2px var(--accent); outline: none;`
    (outline/outline-offset removed).
- Added regression tests in `ralphman/tests/css.test.js`
  ("item list selection indicator" describe block):
  - selected item uses inset box-shadow and no outline,
  - focus ring uses inset box-shadow with `outline: none` and no
    `outline-offset`,
  - `.item-list` scroll container geometry (overflow-y, padding) unchanged.
  - Note: the test harness's `expect` has no `.not` chain; used
    `expect(x.includes(...)).toBeFalsy()` instead.
- `node ralphman/tests/run-all.js` passes: 10/10 test files.

## Status

Goal complete; all acceptance criteria met.