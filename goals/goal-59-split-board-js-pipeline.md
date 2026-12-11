# Goal 59: Extract the feature pipeline section from board.js into board-pipeline.js

Depends on goals 57 and 58. Third step of the board.js split (goals
57-61). Frontend-only change (`ralphman/static/js/` +
`static/partials/foot.html` + `ralphman/tests/load.js`). No behavior
changes.

## Why

The feature dialog's pipeline section plus its live SSE handlers is the
next-largest cohesive chunk of `board.js` — roughly lines 723-1146 (~420
lines). It is self-contained around the feature dialog's pipeline/history
tabs and the `board`-channel pipeline events. Extracting it after the goal
dialog leaves board.js with the board rendering, drag-and-drop, feature
dialog shell, and wiring.

## Current structure (verified)

Section markers in `board.js` (verify line numbers against current code):

- `// -- feature dialog: pipeline section` (~723): `outcomeSummary`,
  `formatDurationSeconds`, `formatDuration`, `stepMetaText`,
  `buildAttentionBlock`, `attentionNote`, `renderFeaturePipeline`,
  `buildPipelineRun`, `buildPipelineStep`, `buildProposalRow`,
  `findStepTranscript`, `appendPipelineEvent`.
- `// -- live pipeline updates` (~1002): `onPipelineEvent`,
  `updateRunLine`, `updateStepLine`, `updateProposalStatus`,
  `onPipelineEventRow`.
- Also in this region: `renderFeatureHistory`, `buildFeatureHistoryRow`,
  `setFeatureTab` (the feature dialog's tab switcher) — move these with
  the pipeline section if they travel cleanly; otherwise leave them in the
  feature dialog (goal 60).

State it touches: `state.selectedFeature`, `state.pipeline`,
`state.pipelineSteps`, `state.expandedRuns`. These are set/reset by the
feature dialog open/close code in board.js (~536-571). The SSE dispatch
lives in `wireStream()` / `attachStreams()` near the bottom of board.js
(~1980+).

## What to build

1. **Create `ralphman/static/js/board-pipeline.js`** — `"use strict";`,
   plain browser script. Define `function createPipelineModule(deps) { ... }`
   following the factory convention. It needs: `api`, `setMessage`, the
   shared `el` entries for the pipeline/history/tab buttons, and access to
   `selectedFeature` / `pipeline` / `pipelineSteps` / `expandedRuns`.

   Decide where that state lives: either move it into the pipeline module
   (with board.js calling its reset/load hooks from the feature dialog
   open/close), or keep it in board.js and pass it in via a `shared`
   accessor. Pick whichever keeps the diff smallest and behavior
   identical.

2. **SSE wiring**: `onPipelineEvent` and friends are dispatched from
   `wireStream()` / `attachStreams()` in board.js. Keep the dispatch in
   board.js and have it call the module's handler, OR expose the module's
   handler for board.js to register — behavior must be identical.

3. **Wire the script tag**: add
   `<script src="js/board-pipeline.js"></script>` to
   `ralphman/static/partials/foot.html` BEFORE `js/board.js`.

4. **Wire the test loader**: add `"board-pipeline.js"` to the file list in
   `loadClientModules()` in `ralphman/tests/load.js`, before `"board.js"`.

5. **Verify**: `cd ralphman && node tests/run-all.js` — all tests pass.
   `board.test.js` tests pipeline rendering, transcript loading, and
   pipeline SSE events heavily and must pass UNCHANGED.

## Constraints

- No behavior changes. DOM ids and API calls identical.
- Fix the source, not the tests.
- Follow existing code style and comment conventions.

## Definition of done

- `ralphman/static/js/board-pipeline.js` exists with the pipeline factory;
  `board.js` no longer defines the pipeline functions.
- `foot.html` and `tests/load.js` load `board-pipeline.js` before
  `board.js`.
- `cd ralphman && node tests/run-all.js` fully green (12/12 files),
  `board.test.js` unchanged.
- `board.js` dropped by roughly 400 lines.