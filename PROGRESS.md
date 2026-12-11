# Goal 73 progress

## Done (previous iterations)

- **dom.js**: added `domSetMessage(node, text, severity)`,
  `SCROLL_BOTTOM_THRESHOLD` (40), `isAtBottom(node)`, `scrollBottom(node)`,
  `textNode(className, text)`, `renderEmpty(container, className, text)`,
  `makeToggle(trigger, body, opts)` (opts: `expanded`, `onExpand`; returns
  the toggle handler), and `setHidden(node, bool)`.
- **board-helpers.js**: `setMessage` delegates to `domSetMessage(byId(...))`;
  local `isAtBottom`/`scrollBottom`/`textNode` removed; `buildCollapsible`
  uses `makeToggle` with an `onExpand` that adds the seq to `expandedSeqs`.
- **chat.js**: private `isAtBottom`/`scrollToBottom`/`BOTTOM_THRESHOLD`
  deleted; call sites use `isAtBottom(el.chatMessages)` /
  `scrollBottom(el.chatMessages)`; private `setMessage` delegates to
  `domSetMessage(el.chatMessage, ...)`.
- **feeder.js**: `appendLog` uses `isAtBottom(node)` / `scrollBottom(node)`.

## Done this iteration

- **goals.js / settings.js**: the boolean-`isError` `setMessage` copies now
  delegate to `domSetMessage(el.editorMessage / el.settingsMessage, text,
  isError ? "error" : undefined)`.
- **renderEmpty adoption**: board-goal-dialog.js (goalHistory empty +
  error, goalDetailBody empty), board-feature-dialog.js (featureGoals
  empty), board-pipeline.js (featurePipeline empty, transcript
  "No events recorded." + error, featureHistory empty + error).
- **board-pipeline.js**: added `const PIPELINE_EMPTY_CLASS =
  "board-history-empty"` at the top of the module; `appendPipelineEvent`
  now queries `"." + PIPELINE_EMPTY_CLASS` and uses `clear(container)`
  instead of `innerHTML = ""`.
- **makeToggle adoption** in board-pipeline.js: `buildPipelineRun` uses
  `makeToggle(line, body, { expanded: state.expandedRuns.has(run.id),
  onExpand: () => state.expandedRuns.add(run.id) })` (collapse no longer
  deletes from the Set — consistent with the buildCollapsible decision;
  nothing else reads expandedRuns except re-render); `buildPipelineStep`
  uses `makeToggle(line, transcript, { onExpand: () => loadStepTranscript(...) })`.
- **setHidden adoption** (opportunistic, board files only):
  board-feature-dialog.js (featureDialog open/close, btnFeatureStop,
  featureDescription, featureEditForm), board-goal-dialog.js (goalDetail/
  goalEventsWrap/goalHistory tabs, goalDialog sync, goalEditForm),
  board-pipeline.js (feature tab panels), board.js (goalThinking).
- **tests/load.js**: `__exports` now includes `byId, domSetMessage,
  isAtBottom, scrollBottom, textNode, renderEmpty, makeToggle, setHidden`.
- **tests/dom.test.js**: added suites for domSetMessage (severity classes,
  stale-class removal, unknown severity), isAtBottom/scrollBottom (40px
  threshold), textNode/renderEmpty, makeToggle (aria-expanded sync, initial
  expanded, onExpand only on show), setHidden (coercion). All 30 dom tests
  pass (`node ralphman/tests/dom.test.js`).

## Done this iteration (final)

- **Fixed the setHidden inversions** exactly as diagnosed: board-goal-dialog
  (sync, tabs, goalEditForm), board-feature-dialog (btnFeatureStop,
  featureEditForm), board-pipeline (tabs), board.js (goalThinking).
- **Fixed a second regression**: `renderFeaturePipeline` used
  `renderEmpty` for the "No pipeline runs yet." placeholder, which
  cleared the container and wiped the attention block appended just
  above it. Reverted to append-only `textNode(PIPELINE_EMPTY_CLASS, ...)`
  with a comment explaining why.
- All board tests + dom tests pass; `python run_tests.py` is fully
  green (16/16 files). The previously failing Python
  `test_consumer_shutdown` passes now without any change (flaky /
  environmental, unrelated to the JS refactor).

## (superseded) Current failure (the ONE thing left)

`python run_tests.py` is red. Two kinds of failures:

1. **JS board tests (~16 failures)**: every test that asserts
   `dom.getElementById("goal-dialog").hidden` / `feature-dialog.hidden`
   after open/close fails. **Root cause found (by inspection, fix not yet
   applied)**: in board-goal-dialog.js `sync()` I inverted the condition
   when adopting setHidden. Original:
   `el.goalDialog.toggleAttribute("hidden", !shared.getSelectedGoal())`
   (hidden when NO goal is selected). My edit:
   `setHidden(el.goalDialog, Boolean(shared.getSelectedGoal()))`
   — which hides the dialog exactly when a goal IS selected. Debug run
   confirmed: after `openGoal('g1')`, `selectedGoal === "g1"` but
   `goal-dialog.hidden === true`.
   **Rule**: `setHidden(node, bool)` hides when bool is true — exactly
   like `toggleAttribute("hidden", bool)`. The bool must be copied
   verbatim from the original call, NOT negated. Every setHidden edit
   that replaced a negated condition was inverted; fix each to:
   - board-goal-dialog.js sync(): `setHidden(el.goalDialog,
     !shared.getSelectedGoal())`.
   - board-goal-dialog.js tabs: `setHidden(el.goalDetail, state.goalTab
     !== "goal")`, `setHidden(el.goalEventsWrap, state.goalTab !==
     "events")`, `setHidden(el.goalHistory, state.goalTab !==
     "history")`.
   - board-goal-dialog.js goalEditForm: `setHidden(el.goalEditForm,
     !(state.editingGoal && editable))`.
   - board-feature-dialog.js btnFeatureStop: `setHidden(el.btnFeatureStop,
     !inFlight)`; featureEditForm: `setHidden(el.featureEditForm,
     !state.editingFeature)`. (featureDialog open/close and
     featureDescription branches used explicit true/false and are fine.)
   - board-pipeline.js tabs: `setHidden(el.featureGoals, shared.getFeatureTab()
     !== "goals")` and likewise `!== "pipeline"` / `!== "history"`.
   - board.js goalThinking: `setHidden(el.goalThinking, !running)`.
   Then re-run `node ralphman/tests/board-*.test.js`.
2. **Python `test_consumer_shutdown`**: 1 failure
   (`test_shutdown_with_pending_notification_leaves_recoverable_state`,
   "Chat not found" / "unable to open database file"). This looks
   unrelated to the JS refactor (no Python files were touched); check
   whether it fails on a clean checkout (`git stash` + run that one
   test) before spending time on it.

## Remaining checklist

1. Fix the board dialog hidden-state regression (see above).
2. Re-run `node ralphman/tests/board-*.test.js` and `python run_tests.py`
   until green.
3. Commit everything (workspace is currently uncommitted).