# Goal 76 progress

## Iteration 1 (inspection only — no code changes yet)

### Findings

- **Deps wiring (item 1) is already done.** There is no `boardHelpers`
  bag anywhere in `ralphman/static/js` or `ralphman/tests`. The three
  factories (`createPipelineModule`, `createFeatureDialogModule`,
  `createGoalDialogModule`) take only `{ api, el, shared, expandedSeqs,
  pipeline }`; `setMessage`/`buildEventNode`/`buildHistoryRow`/
  `formatDurationSeconds` are read as shared globals, and the header
  comments in each module already document that. Nothing to remove.
- **Leftover sweep (item 3) is clean.** No `truncateText` anywhere;
  `isAtBottom` defined only in dom.js; `formatTokens` only in format.js;
  `GOAL_COLUMN_LABELS` only in board-helpers.js. The private
  `setMessage` wrappers in chat.js/goals.js/settings.js are thin
  `domSetMessage` wrappers (not duplication). No stale "duplicated
  here / keeps its copy" comments found.
- **Tests are green:** `node ralphman/tests/run-all.js` → 16/16 files,
  66 passed, 0 failed (RESULT: PASS). `python run_tests.py` not yet run
  this iteration.

### Remaining work

1. **h() adoption (item 2)** — the only real work left. `h()` lives in
   dom.js (loaded before all board files per foot.html and
   tests/load.js). Planned conversions (all pure
   createElement/className/textContent/addEventListener chains):
   - board-pipeline.js: `buildAttentionBlock` (outer div + resolve
     button), `buildProposalRow` (title/rationale/status/open-button
     chain), `buildPipelineRun` (line/body), `buildPipelineStep`
     (line/transcript).
   - board-goal-dialog.js: tag-chip loop + add-tag input/button in
     `renderGoalTags`, comment rows + comment box in
     `renderGoalComments`, iteration-rail buttons in
     `renderIterationRail`.
   - board.js: `buildFeatureCard` static child rows (title, attention,
     desc, summary, roundLine, goals, stop button). Leave the keyed
     renderList builders (board-helpers.js `buildGoalRow`,
     `buildHistoryRow`) alone per the goal's constraint.
   - Note: `h()` string children become plain text nodes, so keep
     `textNode(class, ...)` where the class matters (e.g.
     "board-pipeline-attention-why", "board-goal-empty").
2. **Comment fixes found during the sweep:**
   - board.js ~line 98: "The column labels live in board-pipeline.js"
     is stale — feature history labels are `COLUMN_LABELS` inside
     board-pipeline.js, but goal labels live in board-helpers.js;
     reword.
   - board-goal-dialog.js ~line 36: "the pipeline transcript (board.js)"
     is stale — the transcript lives in board-pipeline.js.
   - board-goal-dialog.js ~lines 62-63 and 81-84: two overlapping
     "shared builders live in board-helpers.js" comments; collapse to
     one (note textNode/isAtBottom/scrollBottom/makeToggle are in
     dom.js, not board-helpers.js).
3. **Optional (behaviour-preserving):** board-pipeline.js's private
   `COLUMN_LABELS` (Draft/Running/Reviewing/Complete/Attention) could
   move to board-helpers.js next to `GOAL_COLUMN_LABELS` for symmetry;
   tests only assert "Draft"/"Running"/"Attention" so casing is safe.
   Not required by the goal.
4. After edits: run `node ralphman/tests/run-all.js` and
   `python run_tests.py`; both must be green. Then commit.

## Iteration 2 (h() adoption landed; JS suite green)

### Done

- **h() conversions** (all pure createElement/className/textContent/
  addEventListener chains):
  - board-pipeline.js: `buildAttentionBlock`, `buildPipelineRun`,
    `buildPipelineStep`, `buildProposalRow`, and the live-update
    "Open goal" button in `updateProposalStatus`.
  - board-goal-dialog.js: iteration-rail buttons (`renderIterationRail`),
    tag-chip loop + add-tag input/button (`renderGoalTags`), comment
    rows + comment box (`renderGoalComments`).
  - board.js: `buildFeatureCard` static child rows (title, attention,
    desc, summary, roundLine, goals, stop button) — appended via a
    `for (const child of [...]) div.appendChild(child)` loop.
- **Comment fixes**: board.js COLUMNS comment reworded (feature labels
  in board-pipeline.js, goal labels in board-helpers.js);
  board-goal-dialog.js "pipeline transcript (board.js)" →
  "(board-pipeline.js)"; the two overlapping "shared builders live in
  board-helpers.js" comments collapsed into one (noting dom.js /
  board-helpers.js).
- **Harness gotchas found** (test FakeElement limitations, not real
  browser behaviour):
  - `div.append(...)` is not implemented in tests/harness.js — use
    appendChild.
  - `h()` string children become plain text nodes, so the test
    `textContent` aggregation differs; the tag-chip loop was reverted
    to explicit createElement/appendChild (the chip's text node must
    stay a direct child alongside the remove button).
  - Nested `h(...)` children passed directly as arguments to an
    outer `h()` call also broke a test; assign to a local and
    appendChild instead.
- **Tests**: `node ralphman/tests/run-all.js` → 16/16 files, 66
  passed, 0 failed (RESULT: PASS).

### Remaining work

1. Run `python run_tests.py` (full suite) — not yet run this
   iteration.
2. Optional (not required): move board-pipeline.js's private
   `COLUMN_LABELS` to board-helpers.js next to `GOAL_COLUMN_LABELS`.
3. Commit everything (board.js, board-pipeline.js,
   board-goal-dialog.js, PROGRESS.md, GOAL.md, deleted
   goals/goal-76-js-board-cleanup.md) once the full suite is green.

### Next step

Run `python run_tests.py`; if green, commit and finish.