# Progress

## Goal 51: labelled read-only blocks for all three card fields — DONE

Changes:
- `ralphman/static/partials/view-board.html`: added `goal-detail-title`
  and `goal-detail-description` divs above `goal-detail-body` in the
  Goal tab.
- `ralphman/static/js/board.js` + `ralphman/tests/board-fixtures.js`:
  added `goalDetailTitle` / `goalDetailDescription` to the element maps.
- `ralphman/static/js/board-goal-dialog.js`:
  - New `renderGoalTitle` (heading "Title" + card title) and
    `renderGoalDescription` (heading "Description", empty state
    "No description." via `board-goal-empty`).
  - `renderGoalBody` now prepends a "Goal text" heading; empty state
    unchanged.
  - `renderGoalDetail` order: Title, Description, Goal text, progress,
    prompt, tags, links, comments.
  - `sync()` clears the two new blocks on close.
- `ralphman/tests/board-goal-dialog.test.js`: extended the "opening a
  goal shows the Goal tab by default with the full body" test with
  assertions for the Goal text heading, Description block (heading +
  empty state) and Title block.

Verification:
- `node board-goal-dialog.test.js`: 25 passed, 0 failed.
- `node run-all.js`: 18/18 JS test files passed.
- `python run_tests.py`: VERDICT PASS (python 1703 tests, js 18 files,
  0 failures).
- No Python files touched; no edit-form or Events/History changes.