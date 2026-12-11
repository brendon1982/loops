# Goal 60: Extract the feature dialog from board.js into board-feature-dialog.js

Depends on goals 57, 58, 59. Fourth step of the board.js split (goals
57-61). Frontend-only change (`ralphman/static/js/` +
`static/partials/foot.html` + `ralphman/tests/load.js`). No behavior
changes.

## Why

After goals 57-59 remove the helpers, goal dialog, and pipeline section,
the feature dialog shell is the next cohesive chunk to extract. This
leaves `board.js` as the board-rendering core: columns, feature cards,
nested goal rows, drag-and-drop, system controls, SSE refresh, and
top-level wiring — a manageable size the loop can read in one pass.

## Current structure (verified)

Section markers in `board.js` (verify line numbers against current code):

- `// -- feature dialog` (~536): `openFeature` / feature selection,
  `closeFeature`, `renderFeatureDialog`, `renderFeatureEditForm`,
  `toggleFeatureEdit`, `saveFeatureEdit`, `renderFeatureGoals`,
  `buildFeatureGoalRow`.
- The feature dialog button/tab listeners in `wire()` (~2122):
  `btnFeatureClose`, `btnFeatureEdit`, `btnSaveFeature`, `btnFeatureStop`,
  `featureTabGoals`, `featureTabPipeline`, `featureTabHistory`.

State it touches: `state.selectedFeature`. The pipeline/history tabs
inside the feature dialog are owned by the pipeline module (goal 59); the
tab switcher (`setFeatureTab`) may live in either the feature dialog or
the pipeline module depending on how goal 59 resolved it.

## What to build

1. **Create `ralphman/static/js/board-feature-dialog.js`** — `"use strict";`,
   plain browser script. Define
   `function createFeatureDialogModule(deps) { ... }` following the
   factory convention. It needs: `api`, `setMessage`, `findFeature`, the
   shared `el` entries for the feature dialog, and access to
   `selectedFeature`.

2. **Coordinate with the pipeline module**: the feature dialog module
   should call the pipeline module's render hook for the pipeline/history
   tabs, OR the tab switching stays in board.js. Pick the smallest clean
   seam; behavior identical. Do not duplicate the pipeline rendering.

3. **Move the feature dialog listeners** from `wire()` into the module
   (or keep them in board.js delegating to the module — your call,
   behavior identical).

4. **Wire the script tag**: add
   `<script src="js/board-feature-dialog.js"></script>` to
   `ralphman/static/partials/foot.html` BEFORE `js/board.js`.

5. **Wire the test loader**: add `"board-feature-dialog.js"` to the file
   list in `loadClientModules()` in `ralphman/tests/load.js`, before
   `"board.js"`.

6. **Verify**: `cd ralphman && node tests/run-all.js` — all tests pass.
   `board.test.js` tests the feature dialog (description, edit form, goal
   list row identity, stop button) and must pass UNCHANGED.

## Constraints

- No behavior changes. DOM ids and API calls identical.
- Fix the source, not the tests.
- Follow existing code style and comment conventions.

## Definition of done

- `ralphman/static/js/board-feature-dialog.js` exists with the feature
  dialog factory; `board.js` no longer defines the feature-dialog
  functions.
- `foot.html` and `tests/load.js` load `board-feature-dialog.js` before
  `board.js`.
- `cd ralphman && node tests/run-all.js` fully green (12/12 files),
  `board.test.js` unchanged.
- `board.js` is now the board-rendering core (columns, cards, goal rows,
  drag-and-drop, system controls, SSE, wiring) at a readable size.