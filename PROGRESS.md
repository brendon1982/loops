# Progress — Goal 72: shared formatting utilities in format.js

## Done

- Created `ralphman/static/js/format.js` with pure helpers:
  - `formatTokens` (moved verbatim from board-pipeline.js, chat.js, runs.js;
    all three local copies and their "duplicated here" comments deleted)
  - `formatDurationSeconds` (moved out of board.js; removed from the
    `boardHelpers` bags in board.js and from the destructuring in
    board-pipeline.js and board-goal-dialog.js)
  - `formatDate` (moved out of board-helpers.js)
  - `truncate` (moved out of board-helpers.js, null-safe; absorbed
    tool-bubble.js's `truncateText` — deleted, callers in runs.js,
    tool-bubble.js and chat.js repointed at `truncate`)
  - `metaLine(...parts)` — new; joins non-empty parts with " · ". Adopted
    in board-goal-dialog.js (`iterationEntryText`), board-pipeline.js
    (`stepMetaText`, `updateStepLine`).
- Load order: `format.js` added to `tests/load.js` (right after dom.js,
  before every consumer) and to `static/partials/foot.html`.
  `tests/load.js` exports the new helpers via `__exports`.
- Added `ralphman/tests/format.test.js` (15 tests: boundary cases for
  formatTokens 0/<1000, null/undefined in truncate, falsy epoch in
  formatDate, rounding in formatDurationSeconds, metaLine empty-part
  skipping).

## Verification

- `node ralphman/tests/format.test.js` — 15 passed.
- `node ralphman/tests/run-all.js` — 16/16 files, RESULT: PASS.
- `python run_tests.py` — RESULT: PASS (js: PASS).

Goal 72 complete.