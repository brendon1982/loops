# Progress

## Goal 60: Extract the feature dialog from board.js — COMPLETE

- Created `ralphman/static/js/board-feature-dialog.js` with
  `createFeatureDialogModule(deps)` following the factory convention
  (same shape as board-goal-dialog.js / board-pipeline.js). It owns:
  `open`/`close`/`render`, the description block, the edit form
  (private `editingFeature` flag), the goal list + row builder +
  `moveGoal`, and a `wire()` for the dialog buttons (close/edit/save/
  stop). Deps: `api`, `el` (feature-dialog entries), `shared`
  (get/setSelectedFeature, getSystem, findFeature, attachStreams,
  refresh, stopFeature, openGoal), `pipeline` (the board-pipeline.js
  facade — no duplicated pipeline rendering), `boardHelpers`
  (setMessage).
- `board.js` (987 → 843 lines): removed the feature-dialog functions
  and `state.editingFeature`; instantiates `featureDialog` and
  delegates `openFeature`/`closeFeature`/`moveGoal` through the
  facade; the pipeline module's `shared.renderFeatureDialog` now
  points at `featureDialog.render` via a lazy arrow (avoids the
  const-TDZ at module construction). The tab switcher stays in
  board.js delegating to `pipeline.setFeatureTab` (smallest seam —
  the pipeline module owns the tab state).
- `static/partials/foot.html`: added
  `<script src="js/board-feature-dialog.js"></script>` before
  `js/board.js`.
- `tests/load.js`: added `"board-feature-dialog.js"` before
  `"board.js"` in the file list.
- Verified: `cd ralphman && node tests/run-all.js` → 12/12 files,
  0 failures. `board.test.js` unchanged (no diff).
