# Progress — Goal 59: extract the pipeline section from board.js

## Status: COMPLETE (verified, ready to commit)

## What was done

- Created `ralphman/static/js/board-pipeline.js` (~505 lines):
  `createPipelineModule(deps)` factory following the goal-58 convention.
  It owns the pipeline section state (`pipeline`, `pipelineSteps`,
  `expandedRuns`) plus the shared `expandedSeqs` (handed in via deps),
  and contains: the pipeline renderers (outcomeSummary, stepMetaText,
  buildAttentionBlock/attentionNote, renderFeaturePipeline,
  buildPipelineRun/Step/ProposalRow, loadStepTranscript,
  findStepTranscript, appendPipelineEvent), the live SSE handlers
  (onPipelineEvent, reloadPipeline, updateRunLine/StepLine/ProposalStatus,
  onPipelineEventRow), resolveAttention, the feature history tab
  (loadFeatureHistory, renderFeatureHistory + its own COLUMN_LABELS
  copy), the tab switcher (setFeatureTab), and reset()/load() hooks for
  openFeature/closeFeature.
- `board.js` shrank 1377 → 987 lines (−390). It keeps: the feature
  dialog shell (open/close/edit/goals), formatDurationSeconds and
  buildHistoryRow (shared with the goal dialog), the SSE wiring in
  wireStream() (now delegating to `pipeline.onPipelineEvent` /
  `pipeline.onPipelineEventRow`), and the module facade. The returned
  board module re-exports the pipeline handlers (resolveAttention,
  onPipelineEvent, onPipelineEventRow, loadStepTranscript,
  reloadPipeline, setFeatureTab) so board.test.js passes unchanged.
- Deps: `api`, `el` (full map; module uses the pipeline/history/tab
  entries), `expandedSeqs`, `shared` accessors (getSelectedFeature,
  getFeatureTab/setFeatureTab, findFeature, refresh,
  renderFeatureDialog, openGoal), `boardHelpers` (setMessage,
  buildEventNode, buildHistoryRow, formatDurationSeconds).
- `static/partials/foot.html`: added `js/board-pipeline.js` before
  `js/board.js`.
- `tests/load.js`: added `"board-pipeline.js"` before `"board.js"` in
  the file list.

## Verification (actually run)

- `node tests/board.test.js` → 76 passed, 0 failed (test file
  unchanged).
- `node tests/run-all.js` → 12/12 test files passed, RESULT: PASS.
- `node --check` clean on both board.js and board-pipeline.js.

## Bug found and fixed during the iteration

- board.js called `pipeline.renderFeaturePipeline(...)` from
  renderFeatureDialog, but the module's return object initially omitted
  it, throwing mid-openFeature (empty pipeline section, missing
  feature channel). Fixed by exposing `renderFeaturePipeline` in the
  module's return object.

## Next step

- Commit the workspace changes (goal 59). No further work remains.