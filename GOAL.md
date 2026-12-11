# Goal 76: Board JS cleanup — adopt h(), simplify deps wiring, full test pass

Depends on goals 72, 73, 74 and 75 (all extractions and
convergences landed).

## Context

The final cleanup goal for the board client-side refactor audit. The
previous goals moved the duplicated code; this one removes the
plumbing that existed only to hand it around, adopts the existing
`h()` helper where it shortens the board builders, and makes sure
the whole suite is green.

## What to build

1. **Simplify the board.js deps wiring.** After goals 72–74 the
   `boardHelpers` bag passed from board.js to the pipeline, feature
   dialog and goal dialog modules should be empty or gone entirely
   (setMessage wrapper, buildEventNode, buildHistoryRow and
   formatDurationSeconds are all shared-scope globals now). Remove
   the bag from `createPipelineModule`, `createFeatureDialogModule`
   and `createGoalDialogModule` deps, from board.js's construction
   of the three facades, and update the header comments in each
   module that document the bag.

2. **Adopt `h()` opportunistically** in the board builders where it
   clearly shortens the code — e.g. `buildAttentionBlock` and
   `buildProposalRow` (board-pipeline.js), the tag-chip loop and
   comment box (board-goal-dialog.js), the feature card's static
   child rows (board.js `buildFeatureCard`). Do NOT do a sweeping
   rewrite: only convert chains that are pure
   createElement/className/textContent/addEventListener sequences,
   and only where the result is visibly shorter. Leave keyed
   renderList builders alone if converting them would hurt the
   in-place `update()` readability.

3. **Sweep for leftovers.** Grep for any remaining references to
   the deleted copies (`truncateText`, private `isAtBottom`,
   `formatTokens` definitions outside format.js, `GOAL_COLUMN_LABELS`
   definitions outside board-helpers.js) and for stale comments that
   describe the old duplication ("duplicated here because chat.js
   keeps its copy private", "stays in board.js", etc.).

4. **Tests.** Update any test that referenced moved/renamed helpers
   (board-render.test.js, board-pipeline.test.js,
   board-goal-dialog.test.js, board-feature-dialog.test.js,
   dom.test.js, chat.test.js, runs.test.js). Run the full suite
   (`python run_tests.py`) and the JS tests directly
   (`node ralphman/tests/run-all.js` or the project's runner) until
   green.

## Constraints

- No new utilities in this goal — cleanup and adoption only.
- Behaviour must be identical; this goal must not change any
  user-visible output.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The boardHelpers bag is gone (or trivially small); no duplicate
  helper definitions or stale duplication comments remain anywhere
  in static/js; h() adoption landed where it paid off; the full test
  suite is green.