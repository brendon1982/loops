# Progress — Goal H5: Cosmetic h() sweep

## Done — COMPLETE

All conversions from GOAL.md are written and the full suite is green
(`python run_tests.py` → 17/17 PASS, js: PASS; `node tests/run-all.js`
→ 17/17 files, 0 failures).

- **board-helpers.js**: `buildGoalRow`, `buildHistoryRow` (uses
  `metaLine` for the joined line), `buildEventWrapper`, `buildCollapsible`
  converted to `h()`.
- **board.js**: `buildFeatureCard` outer div + child list converted to
  `h()` (draggable, dataset, dragstart/dragend/click via `on`).
- **chat.js**: `buildChatItem`, `buildRoleLine`, `buildUsageReadout`,
  and `appendMessage`'s `<pre class="chat-message-body">` branches
  (now `textNode("chat-message-body", ...)`) converted.
- **runs.js**: `buildRunItem`, `buildIterationItem`, `buildEventBubble`
  converted (excluded `buildCollapsible` untouched).
- **goals.js**: `buildGoalItem` converted.
- **board-goal-dialog.js**: `renderGoalTags`, `renderGoalLinks`,
  `renderGoalComments` converted; comment meta line now
  `metaLine(comment.author || "?", formatDate(comment.created))`.
- **board-pipeline.js**: extracted local `runLineText(run)` using
  `metaLine`, adopted by `buildPipelineRun` and `updateRunLine`.
- Excluded files untouched: settings.js `buildPipelineRow`, runs.js
  `buildCollapsible`, tool-bubble.js (confirmed via `git status` —
  only the seven in-scope JS files are modified).

## Bugs found and fixed this iteration

The 14/17 failing state from the previous iteration traced to two
`h()` misuse bugs in `buildGoalRow` (board-helpers.js):

1. **TDZ crash**: the Open/Move/row-click closures referenced
   `row.dataset.goalId`, but `row` is a `const` declared *after* the
   buttons — and `h()` evaluates `Object.entries(props)` eagerly, so
   the `on: null` ternary threw `Cannot convert undefined or null to
   object` at build time. Fixed by capturing `goal.id` in the closures
   instead (the row's dataset goalId never changes after build).
2. **`on: null`**: `h()` iterates `Object.entries(value)` for the `on`
   prop without a null guard, so `on: cond ? {...} : null` crashed.
   Fixed by using `on: cond ? {...} : {}` (empty handler map is a
   no-op).

## Next step

None — goal achieved. Commit made.