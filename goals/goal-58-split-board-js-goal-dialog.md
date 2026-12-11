# Goal 58: Extract the goal dialog from board.js into board-goal-dialog.js

Depends on goal 57 (board-helpers.js exists). Second step of the board.js
split (goals 57-61). Frontend-only change (`ralphman/static/js/` +
`static/partials/foot.html` + `ralphman/tests/load.js`). No behavior
changes.

## Why

The goal dialog is the largest, most cohesive chunk of `board.js` —
roughly lines 1147-1979 (~830 lines, ~38% of the file). It is also the
cleanest seam: its state is almost entirely private to it, and it makes
zero function calls into the pipeline section. Extracting it first gives
the biggest single reduction in board.js size and proves the factory
pattern the later extractions reuse.

## Current structure (verified)

The goal dialog spans these section markers in `board.js` (verify line
numbers against current code):

- `// -- goal dialog: events` (~1147): `appendEvent`, `renderEvents`,
  `renderFilteredEvents`, `eventMatchesSelection`, and the event-row
  builders (now in board-helpers.js after goal 57).
- `// -- goal dialog: the iteration rail` (~1430): `renderIterationRail`,
  `iterationEntryText`, `iterationDuration`, `selectGoalIteration`.
- `// -- goal dialog: history` (~1516): `renderHistory`, `setGoalTab`.
- `// -- goal dialog: the "Goal" tab` (~1584): `renderGoalDetail`,
  `renderGoalPrompt`, `renderGoalTags`, `renderGoalLinks`,
  `renderGoalComments`.
- `// -- goal dialog: open/close` (~1859): `syncGoalDialog`, `closeGoal`.
- Goal editing (within the above region): `renderGoalEditForm`,
  `toggleGoalEdit`, `saveGoalEdit`.

Its state is dialog-local: `state.selectedGoal`, `state.goalTab`,
`state.goalIterations`, `state.goalEvents`, `state.goalIterationSelection`,
`state.goalDetailTags`, `state.goalDetailCard`, `state.expandedSeqs`,
`state.seenSeqs`. The only cross-boundary call out of this region is
`buildEventNode()` (shared, now in board-helpers.js). Shared helpers it
uses: `setMessage`, `findGoalCard`, `textNode`, `formatDate`, `truncate`,
`isAtBottom`, `scrollBottom`.

## What to build

1. **Create `ralphman/static/js/board-goal-dialog.js`** — `"use strict";`,
   plain browser script. Define a top-level factory following the
   `createBoardModule(deps)` convention:

   ```js
   function createGoalDialogModule(deps) {
     // deps: { api, setMessage, findGoalCard, el, shared }
     //   el     — the goal-dialog entries from board.js's el map
     //   shared — a small accessor for the shared state this module
     //            reads/writes: getSelectedGoal(), getSystem(), etc.
     //            Prefer a tiny accessor object or callbacks over
     //            duplicating state.
     ...
     return { open, sync, close, ... };
   }
   ```

   Move the goal-dialog functions listed above into the factory. The
   dialog-local state (`goalTab`, `goalIterations`, `goalEvents`,
   `goalIterationSelection`, `goalDetailTags`, `goalDetailCard`,
   `expandedSeqs`, `seenSeqs`) becomes private to the module. `selectedGoal`
   and `system.running` stay shared with board.js — read them through the
   `shared` accessor.

2. **board.js keeps**: calling the module's `open`/`sync`/`close`, the
   `wire()` listeners for the goal-dialog buttons (or move those listeners
   into the module — your call, but behavior must be identical), and the
   `refresh()` hooks that call `syncGoalDialog` / `loadGoalIterations`.
   Construct the module inside `createBoardModule` and delegate.

3. **Wire the script tag**: add
   `<script src="js/board-goal-dialog.js"></script>` to
   `ralphman/static/partials/foot.html` BEFORE `js/board.js`.

4. **Wire the test loader**: add `"board-goal-dialog.js"` to the file list
   in `loadClientModules()` in `ralphman/tests/load.js`, before
   `"board.js"`. Expose `createGoalDialogModule` via `__exports` if tests
   need it (they should not — board.test.js drives it through the board).

5. **Verify**: `cd ralphman && node tests/run-all.js` — all tests pass.
   `board.test.js` exercises the goal dialog heavily (events, history,
   tags, links, comments, editing) and must pass UNCHANGED.

## Constraints

- No behavior changes. The goal dialog's DOM ids and API calls stay
  identical.
- If `board.test.js` fails, fix the source, not the test.
- Follow existing code style and comment conventions.

## Definition of done

- `ralphman/static/js/board-goal-dialog.js` exists with the goal-dialog
  factory; `board.js` no longer defines the goal-dialog functions.
- `foot.html` and `tests/load.js` load `board-goal-dialog.js` before
  `board.js`.
- `cd ralphman && node tests/run-all.js` fully green (12/12 files),
  `board.test.js` unchanged.
- `board.js` dropped by roughly 800 lines.