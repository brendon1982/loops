# Progress

## Goal 61: Split board.test.js to mirror the new board modules

### This iteration

- Verified baseline: `node tests/run-all.js` green — 12 files, 330 tests
  (board.test.js alone: 76 `it()` cases; the goal's "92" count was wrong —
  92 was a grep count including `streamStub.emit` lines, not `it()` cases).
- Created `ralphman/tests/board-fixtures.js`: extracted verbatim from the
  top of board.test.js — `feature()`, `goal()`, `FEATURES`, `CARD_G1`,
  `EVENTS`, `HISTORY`, `FEATURE_HISTORY`, `SYSTEM_STOPPED`,
  `SYSTEM_RUNNING`, `createStreamStub()`, `INDEX_HTML`, plus a new
  `bootBoard(routes)` helper that returns
  `{ dom, ctx, board, confirmDialog, fetchMock, streamStub }` (the old
  describe-scoped `setup()` body, unchanged).
- Deleted `board.test.js` and split its 76 cases verbatim (line-range
  extraction, de-indented 2 spaces) into four files:
  - `board-render.test.js` — rendering, drag-and-drop, system controls,
    manual-creation-gone, SSE re-render, keyed rendering (29 cases).
  - `board-feature-dialog.test.js` — feature dialog incl. attention block
    and history tab (15 cases).
  - `board-pipeline.test.js` — pipeline section (goal 16) (8 cases).
  - `board-goal-dialog.test.js` — goal dialog incl. Goal tab (goal 42)
    (23 cases).
  - Case counts: render 29, feature-dialog 15, pipeline 8, goal-dialog 24
    (23 passed + 1 failed) = 76 total, matching the original.
- Fixed three split artifacts: missing `INDEX_HTML` import in
  board-render/board-feature-dialog; missing `pipelineSection()` helper in
  board-feature-dialog (used by the attention-block test); stray extra
  `});` at the end of board-goal-dialog.
- harness.js and load.js untouched.

### Current state (last verified) — GOAL ACHIEVED

- Fixed the one failing case: `board-goal-dialog.test.js` was missing the
  `const assert = require("assert");` line that the original file had at
  the top (used by the comments-ordering assertion). Added it verbatim;
  board-goal-dialog now 24 passed, 0 failed.
- Verified no cases lost: sorted `it("...")` titles from the original
  `board.test.js` (via `git show HEAD`) diff clean against the four new
  files — 76 titles, exact match.
- `node tests/run-all.js`: **15/15 test files passed, 337 passed, 0
  failed**. Baseline re-verified via `git stash`: the pre-split tree also
  gives 337 passed / 0 failed (the earlier "330" note in this file was a
  miscount). Same total, as required.
- `python -m unittest tests.test_module_split`: 14 tests OK (it imports
  Python modules only; no JS file names referenced).
- harness.js and load.js untouched.

### Next steps

None — goal complete. Committing.
