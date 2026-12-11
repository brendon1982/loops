# Progress — Goal 58: extract the goal dialog into board-goal-dialog.js

## Done (final iteration)

- Applied the board.js side of the `expandedSeqs` fix:
  - Added `expandedSeqs: new Set()` back to board.js's state object
    (with a comment noting it is seq-keyed expansion state shared by
    the goal dialog's event thread and the pipeline transcript).
  - Passed it to the module: `createGoalDialogModule({ ...,
    expandedSeqs: state.expandedSeqs })`.
- `node --check` passes on both board.js and board-goal-dialog.js.
- `cd ralphman && node tests/run-all.js` → **12/12 test files pass**
  (66 passed, 0 failed in the last file; board.test.js green and
  unchanged).

## Definition of done — verified

- `static/js/board-goal-dialog.js` exists (679 lines) with the
  `createGoalDialogModule(deps)` factory; board.js no longer defines
  any goal-dialog function (grep for renderGoalDetail/renderEvents/
  renderHistory/syncGoalDialog/closeGoal/renderIterationRail/
  renderGoalEditForm/toggleGoalEdit/saveGoalEdit → no matches).
- `foot.html` loads `js/board-goal-dialog.js` before `js/board.js`.
- `tests/load.js` loads `board-goal-dialog.js` before `board.js`.
- board.js: 1377 lines, down from 1954 (−577 lines).
- board.test.js unchanged (git diff shows no test changes).

## Status

COMPLETE — ready to commit.