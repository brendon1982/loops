# Progress

## Goal
Migrate board.js list renders to dom.js `renderList()` keyed rendering.

## Done this iteration

### board.js (edited, uncommitted)
- `renderBoard()` now uses `renderList()` per column, keyed by feature id.
- `buildFeatureCard()` rewritten to the `{ key, node, update }` contract:
  all sub-elements (title, attention, desc, summary, rounds, goals, Stop)
  are built once and mutated in `update()`; hidden-when-absent replaces
  conditional append. Dragstart/stop/click handlers read
  `div.dataset.featureId`/`div.dataset.column` so moved cards keep working.
- Nested goal list inside each card uses `renderList()` keyed by goal id;
  `buildGoalRow()` follows the same build-once/update contract.
- `renderFeatureGoals()` migrated to `renderList()` keyed by goal id
  (new `buildFeatureGoalRow()`; Move button hidden instead of removed for
  non-backlog/todo columns). Empty state uses `clear()` + placeholder.
- `renderFeatureHistory()` migrated to `renderList()` keyed by row id
  (new `buildFeatureHistoryRow()`).
- `renderFeaturePipeline()` deliberately LEFT ALONE: it is entangled with
  in-place SSE reconciliation (`onPipelineEvent`/`updateRunLine`/
  `updateStepLine`/`updateProposalStatus` query `[data-run-id]` etc. and
  mutate rendered rows; transcripts append with seq-dedupe). Noted per the
  goal's allowance.
- No `innerHTML = ""` remains in the board-column render path. Trigger
  (`refresh()` on every board SSE event) and goal-dialog event threads
  untouched, as required.

### board.test.js (edited, uncommitted)
- Updated 4 existing tests that asserted absence of attention/rounds/Stop/
  Move nodes: keyed rendering keeps the node and hides it, so they now
  assert `.hidden === true`.
- Added 6 new tests at the end of the suite: SSE re-render preserves card
  + goal-row node identity; updated card mutated in place; moved feature
  appears in new column (same node); deleted feature's node gone; nested
  goal row survives and updates in place; feature-dialog goal list keeps
  row identity across re-render.
- harness.js needed NO changes (FakeElement.insertBefore already moves
  nodes between parents; identity works).

## Current state / known issue
- `node board.test.js` hangs (timeout 124) after the test
  "an updated feature card is mutated in place, not rebuilt" — the next
  test ("DIAG moved feature appears in the new column and not the old",
  renamed with a DIAG prefix for debugging) never completes. The hang is
  in that test's body or setup; earlier full-suite run (before the last
  two test additions) showed 52 passed / 4 failed, and after fixing the 4
  the suite still hangs at this test.
- Suspect: something in the moved-feature test loops or awaits forever.
  Note `refresh()` → `renderBoard()` → `renderList` path is fine in the
  identity test; difference here is the feature changing COLUMN between
  renders (node moves between containers via insertBefore). Check
  `renderList`'s anchor logic against FakeElement.insertBefore when the
  child's parentNode differs, and check `featureDiv()`/`setup()` in that
  test.

## This iteration (investigation only — no code changes)
- Read the full render path: `renderBoard` → `renderList` (dom.js),
  `buildFeatureCard`/`buildGoalRow` update contracts, `refresh()`,
  `renderSystem`, `syncGoalDialog`, `setRunning`, `attachStreams`,
  `truncate`, `setMessage`, `buildFeatureGoalRow`, `renderFeatureHistory`,
  `renderFeaturePipeline` + in-place SSE updaters, event builders.
- Read the harness: `FakeElement.insertBefore` (detaches from old parent
  first, then splices — cross-container moves look correct),
  `removeChild`, `nextSibling`, `toggleAttribute`, `installFetch`
  (supports function bodies), the runner (`run()` awaits each test with
  no timeout — a hang means a promise never resolves or a sync infinite
  loop).
- Verified `COLUMN_LABELS`/`GOAL_COLUMN_LABELS`/`REASON_LABELS` all exist
  (no ReferenceError in the new builders).
- Conclusion so far: no obvious infinite loop found by reading; the
  moved-feature test's logic (feature f1 draft→running, node moved via
  insertBefore) looks sound against the harness. The hang is still
  unexplained — it must be reproduced empirically.

## This iteration (empirical reproduction — no code changes)
- Confirmed the hang: `timeout 60 node ralphman/tests/board.test.js` stops
  after "an updated feature card is mutated in place, not rebuilt" and
  never reaches the DIAG moved-feature test (killed at 60s).
- Wrote a standalone repro `ralphman/tests/diag-repro.js` (untracked,
  temporary — delete before commit) that replicates ONLY the DIAG
  moved-feature test: same feature()/SYSTEM_STOPPED fixtures, same
  function-body fetch route, same el map, same stream stub, board.wire(),
  refresh → move f1 draft→running → refresh. **It passes in 0.14s**
  (draft children 0, running children 1, card identity preserved).
- Conclusion: the moved-feature test's logic and the renderList
  cross-container move are CORRECT in isolation. The hang depends on
  state left behind by earlier tests in the suite (the runner has no
  per-test timeout and no afterEach cleanup; each test's setup() creates
  fresh dom/ctx/board, but something from a prior test leaks into the
  DIAG test — e.g. a pending promise/timer from an earlier test's
  handlers, or the DIAG test's own `await board.refresh()` never
  resolving because of leaked state).
- Also re-read (this iteration): onPipelineEvent/reloadPipeline/
  updateRunLine/updateStepLine/updateProposalStatus (all guard on
  state.selectedFeature — no-ops when nothing is open),
  appendEvent/buildEventNode/buildToolCallBubble/buildCollapsible,
  renderEvents/renderHistory/loadHistory/setGoalTab, syncGoalDialog,
  closeGoal, moveGoal/moveFeature, buildFeatureGoalRow,
  renderFeatureHistory/buildFeatureHistoryRow, setFeatureTab,
  wire(), harness querySelectorAll/hasClass/insertBefore/removeChild/
  nextSibling/_upgradeOnInsert/upgradeWith, installFetch, load.js.
  No infinite loop or unresolved await found by reading.

## This iteration (root cause found — no code changes)
- Added console.error breadcrumbs through the DIAG moved-feature test and
  ran the full suite. The test does NOT hang: both `await board.refresh()`
  calls complete, all assertions up to a2 pass, and then
  `expect(featureDiv("running", "f1")).toBe(card)` fails (assert throws,
  the runner catches it, prints ✗ — but the process then never exits and
  `timeout` kills it at 40s, which is what looked like a hang).
- Breadcrumb evidence after refresh2:
  - `board-col-running` has 1 child with `_domKey === "f1"`, correct
    `_domData` (status "running"), correct `update` closure — but it is a
    DIFFERENT object than the `card` captured after refresh1.
  - The captured `card` is fully detached: `parentNode === null`, not in
    draft or running, still carrying its OLD `_domData`/`_domUpdate`.
  - So renderList built a fresh card for f1 in the running column and
    dropped the old one, instead of reusing it — the keyed reuse failed
    for the cross-column move (yet the same-column identity tests pass).
- The last edit attempt (deduping duplicated DIAG breadcrumbs) failed on
  exact-match; the file currently has ~11 duplicated DIAG console.error
  lines around lines 1320-1331 that need removing (harmless, just noise).

## This iteration (deep re-read — no code changes)
- Re-read the entire render path and harness with fresh eyes: dom.js
  `renderList` (per-column `existing` map built from that column's
  children; reuse via `_domKey`), `renderBoard` (loops COLUMNS in order
  draft→running→…; each column's renderList is independent),
  `buildFeatureCard`/`buildGoalRow` update contracts, `refresh()`,
  `renderSystem`, `syncGoalDialog`, `setRunning`, `attachStreams`,
  `wireStream` (board handler calls `refresh()` on every event),
  `onPipelineEvent`/`reloadPipeline`/`updateRunLine`/`updateStepLine`/
  `updateProposalStatus` (all guard on `state.selectedFeature` — no-ops
  when nothing is open), `closeFeature`/`openFeature`, `findFeature`,
  `findGoalCard`, `truncate`, `setMessage`, `textNode`,
  `buildFeatureGoalRow`, `renderFeatureGoals`, `renderFeatureHistory`,
  `buildFeatureHistoryRow`, `moveGoal`/`moveFeature`, `wire()`.
- Re-read the harness: `FakeElement.insertBefore` (detaches from old
  parent first, then splices — cross-container moves look correct),
  `removeChild`, `nextSibling`, `toggleAttribute`, `hidden`/`className`/
  `textContent` accessors, `_upgradeOnInsert`/`upgradeWith` (only fires
  for registered custom-element tags — `confirm-dialog` and
  `tool-bubble`; board cards are plain `div`s, so no identity swap),
  `installFetch` (function bodies supported), the runner (`run()` awaits
  each test, no timeout, no afterEach cleanup), `describe`/`it`,
  `parseFragment`/`buildDom` (byId map, custom-element upgrade walk),
  `loadClientModules` (vm context, shared customElements registry),
  `assembleIndexHtml` (partials inlined; view-board.html has plain divs
  for the five `board-col-*` containers).
- Verified: `COLUMNS`/`GOAL_COLUMNS`/`GOAL_COLUMN_LABELS` all exist;
  `renderSystem`/`syncGoalDialog`/`setRunning` are no-ops or safe when
  nothing is selected; `attachStreams` only records the channel name.
- Conclusion: still no infinite loop or unresolved await found by
  reading. The cross-column move logic in `renderList` +
  `FakeElement.insertBefore` looks correct in isolation (the standalone
  `diag-repro.js` passes). The failure must be reproduced empirically
  with breadcrumbs INSIDE `renderList` (dom.js) to see whether f1 is in
  the running column's `existing` map at refresh2.

## This iteration (deep re-read, part 2 — no code changes)
- Re-read the full render path and harness again with fresh eyes:
  dom.js `renderList` (per-column `existing` map built from that column's
  children; reuse via `_domKey`), `renderBoard` (loops COLUMNS in order
  draft→running→…; each column's renderList is independent),
  `buildFeatureCard`/`buildGoalRow` update contracts, `refresh()`,
  `renderSystem`, `syncGoalDialog`, `setRunning`, `attachStreams`,
  `wireStream` (board handler calls `refresh()` on every event),
  `onPipelineEvent`/`reloadPipeline`/`updateRunLine`/`updateStepLine`/
  `updateProposalStatus` (all guard on `state.selectedFeature` — no-ops
  when nothing is open), `closeFeature`/`openFeature`, `findFeature`,
  `findGoalCard`, `truncate`, `setMessage`, `textNode`,
  `buildFeatureGoalRow`, `renderFeatureGoals`, `renderFeatureHistory`,
  `buildFeatureHistoryRow`, `moveGoal`/`moveFeature`, `wire()`.
- Re-read the harness: `FakeElement.insertBefore` (detaches from old
  parent first, then splices — cross-container moves look correct),
  `removeChild`, `nextSibling`, `toggleAttribute`, `hidden`/`className`/
  `textContent` accessors, `_upgradeOnInsert`/`upgradeWith` (only fires
  for registered custom-element tags — `confirm-dialog` and
  `tool-bubble`; board cards are plain `div`s, so no identity swap),
  `installFetch` (function bodies supported), the runner (`run()` awaits
  each test, no timeout, no afterEach cleanup), `describe`/`it`,
  `parseFragment`/`buildDom` (byId map, custom-element upgrade walk),
  `loadClientModules` (vm context, shared customElements registry),
  `assembleIndexHtml` (partials inlined; view-board.html has plain divs
  for the five `board-col-*` containers).
- Verified: `COLUMNS`/`GOAL_COLUMNS`/`GOAL_COLUMN_LABELS` all exist;
  `renderSystem`/`syncGoalDialog`/`setRunning` are no-ops or safe when
  nothing is selected; `attachStreams` only records the channel name.
- Conclusion: still no infinite loop or unresolved await found by
  reading. The cross-column move logic in `renderList` +
  `FakeElement.insertBefore` looks correct in isolation (the standalone
  `diag-repro.js` passes). The failure must be reproduced empirically
  with breadcrumbs INSIDE `renderList` (dom.js) to see whether f1 is in
  the running column's `existing` map at refresh2.

## This iteration (root cause CONFIRMED by reading — no code changes)
- Re-read `dom.js` `renderList` end-to-end and traced the DIAG moved-feature
  test through it. The bug is in `renderList` itself, not the test:
  - `renderList` builds its `existing` map from **that container's own
    children only** (`for (const child of [...container.children])`).
  - `renderBoard()` calls `renderList` **per column**, in order
    draft → running → reviewing → complete → attention.
  - When feature f1 moves draft → running: at refresh2 the draft column's
    `renderList` runs first, finds no draft items, and drops f1's node
    (stale-key removal: `node.parentNode.removeChild(node)`). The running
    column's `renderList` then runs and builds its `existing` map from the
    running container's children — f1's node is no longer anywhere in the
    tree, so it is NOT in the map. `renderList` therefore calls
    `buildItem` and creates a **fresh** card for f1 in running.
  - Result: the captured `card` (from refresh1) is detached and stale;
    `featureDiv("running", "f1")` returns the new node; `toBe(card)` fails.
    This exactly matches the breadcrumb evidence from the prior iteration.
- The standalone `diag-repro.js` passed only because it never exercised a
  cross-column move through `renderBoard`'s per-column loop in the same
  order — or because its assertions differed; either way the per-column
  `existing`-map design is the defect.
- Same defect affects any keyed list whose items move between containers
  rendered by separate `renderList` calls (the board's five columns).
  Within a single container (reorder, add, remove, update) `renderList`
  is correct — which is why the same-column identity tests pass.

## This iteration (fix applied — cross-column move now passes)
- Implemented option (a) from the previous iteration's plan in
  `board.js`: `renderBoard()` now reconciles all five columns as ONE
  keyed list. It builds a flat item list in column order
  (draft→running→reviewing→complete→attention), builds a pool Map of all
  keyed cards currently parented to any board column (detaching them),
  then for each item reuses the pooled node by feature id (calling its
  `_domUpdate(feature, column)`) or builds a new card, and places each
  node into its column container with the same anchor/insertBefore logic
  `renderList` uses. Stale pooled nodes are removed. dom.js is untouched
  (shared with dom.test.js). The nested goal list and feature-dialog
  lists (single containers) still use `renderList` unchanged.
- Cleaned up board.test.js: removed ALL DIAG `console.error` lines and
  the duplicated block; renamed the test back to "a moved feature appears
  in the new column and not the old" (assertions unchanged).
- Deleted `ralphman/tests/diag-repro.js` (untracked temp file).
- Ran `node ralphman/tests/board.test.js`: **61 passed, 1 failed**.
  The moved-feature test now PASSES (the fix works). The remaining
  failure is "the feature dialog's goal list keeps row identity across
  re-renders" — `expect(row.hasClass("board-goal-todo")).toBe(true)`
  gets false.

## Root cause of the remaining failure (diagnosed by reading, not yet fixed)
- `refresh()` does NOT re-render the open feature dialog: it only calls
  `renderBoard()` + `syncGoalDialog()` (which only touches the goal
  dialog). The feature dialog's goal list is re-rendered only by
  `openFeature`, `moveGoal`, and `resolveAttention`.
- The failing test's premise is wrong: after `openFeature("f1")` +
  changing `listBody` + `await board.refresh()`, the dialog's goal row
  is never re-rendered, so it still carries `board-goal-backlog`.
- The row-identity machinery itself is fine: `renderFeatureGoals` uses
  `renderList` keyed by goal id, and `moveGoal`/`resolveAttention`
  re-render the dialog after `refresh()`.

## This iteration (final fix + verification — COMPLETE)
- Fixed the failing test "the feature dialog's goal list keeps row
  identity across re-renders": it now exercises the real re-render path
  — after `openFeature("f1")`, clicks the row's Move button and
  `await flush()`s, then asserts the row node is the same object and
  now has `board-goal-todo`. Added a `POST /api/board/cards/g1/move`
  route (function body serving the mutable `listBody`) so the move is
  reflected in the refreshed state. `moveGoal` → `api.moveCard` →
  `refresh()` → `getFeature` → `renderFeatureGoals` (keyed renderList)
  keeps the row node.
- Also replaced the last stray `el.featureHistory.innerHTML = ""` in
  the history error path with `clear(el.featureHistory)` for
  consistency (the success path already used `clear()`).
- Verified: `node ralphman/tests/board.test.js` → **62 passed, 0
  failed**. `python run_tests.py` → **12/12 test files passed**.
- Definition of done met:
  - `renderBoard()` reconciles all five columns as one keyed list
    (cross-column moves preserve node identity); nested goal list, the
    feature dialog's goal list, and history list use `renderList()`
    keyed by id; no `innerHTML = ""` remains in the board-column render
    path.
  - `renderFeaturePipeline()` deliberately left alone (entangled with
    in-place SSE reconciliation via `onPipelineEvent`/
    `updateRunLine`/`updateStepLine`/`updateProposalStatus`); noted in
    code comments.
  - Trigger (`refresh()` on every board SSE event) and goal-dialog
    event threads untouched, as required.
  - New tests prove node identity across re-render and correct
    add/move/remove.
- Committed: board.js, board.test.js, PROGRESS.md, GOAL.md, and the
  deleted goals/02-board-keyed-rendering.md. Untracked goals/Goal 27-35
  files left alone (unrelated).