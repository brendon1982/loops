# Progress

## Iteration 1 — implemented both parts of Goal 44

### Part 1 — unified history renderer (done)
- `ralphman/static/js/board.js`: added shared `buildHistoryRow(row, labels)`
  that renders date, from → to (using the passed column-label map), reason,
  and appends `· exit_status` / `· error` when present. Returns the
  `{ key, node, update }` entry for keyed rendering.
- `renderFeatureHistory` now uses `renderList` + `buildHistoryRow(row,
  COLUMN_LABELS)` (feature statuses); the old `buildFeatureHistoryRow` was
  removed.
- Goal `renderHistory` now also uses `renderList` + `buildHistoryRow(row,
  GOAL_COLUMN_LABELS)` (was a manual loop; gained keyed-render behaviour and
  identical row shape).

### Part 2 — feature description (done)
- `view-board.html`: added `<div id="feature-description"
  class="board-feature-description" hidden>` under the panel header; changed
  `#feature-edit-description` from `<input>` to `<textarea rows="4">`.
- `board.js`: new `featureDescription` element ref; `renderFeatureDescription`
  (full text via `textNode`, hidden when empty) called from
  `renderFeatureDialog`. Edit form wiring unchanged (textarea `.value`
  round-trips).
- `board.css`: `.board-feature-description` / `.board-feature-description-text`
  rules (pre-wrap, word-break).

### Tests
- Added 4 tests to `ralphman/tests/board.test.js`: description block shown
  with full text; hidden when empty; edit field is a TEXTAREA with rows=4;
  feature history rows show exit_status/error.
- Last full run before the final test fix: 75 passed, 1 failed — the failing
  test ("feature history rows show exit status and error like goal history")
  was missing the `/api/board/features/f1` route; the fix (adding that route)
  was applied but **the test suite has not been re-run since**.

## Iteration 2 — verified and committed
- Re-ran `node board.test.js`: **76 passed, 0 failed** (the route fix
  resolved the last failure).
- Ran `node run-all.js`: **12/12 test files passed**.
- Committed all changes with a descriptive message.

Goal 44 is complete.