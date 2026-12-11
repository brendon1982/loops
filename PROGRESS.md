# Progress — Goal H2 (relocate generic helpers, adopt loadGuarded)

## Done (cumulative)

1. **Relocation**: `createSeqTracker` and `loadGuarded` moved from
   `ralphman/static/js/board-helpers.js` to `ralphman/static/js/dom.js`
   (load-order safe). board-helpers.js header updated; consumer comments
   in board-goal-dialog.js, board-pipeline.js and chat.js updated.
2. **loadGuarded extended** with an optional 4th parameter
   `onError(err)`: on failure, if `onError` is given it runs instead of
   the fallback `apply(null)`. Justification: runs.js shows fetch errors
   in the config/events panes, so the callback keeps visible behaviour
   unchanged without a thin catch wrapper.
3. **runs.js adoption**: `openRun` and `openIteration` go through
   `loadGuarded` with `onError` callbacks reproducing the old error panes.
   - `openRun`'s apply callback is synchronous, so `openIteration` is
     fire-and-forget inside it (an earlier iteration accidentally put
     `await` inside the non-async apply callback — syntax error, fixed).
   - `openIteration`'s stale guard is `() => state.selectedRun !== runId`
     (run only). The earlier iteration's guard also checked
     `state.selectedIteration !== iteration`, but openIteration sets
     selectedIteration synchronously *before* fetching, so that clause
     classified its own in-flight request as stale — the apply never ran.
     The "Loading..." placeholders in the events/system-prompt panes were
     also restored (dropped in the earlier iteration).
4. **chat.js adoption**: `open` goes through `loadGuarded` with guard
   `() => state.selected !== null && state.selected !== id` (stale iff
   the user has selected some *other* chat) and
   `onError: (err) => setMessage(err.message, "error")`. The earlier
   `openError`-flag scheme was broken (guard evaluated stale on a fresh
   open). `reconcile` deliberately left alone (catch-and-retry semantics
   differ).
5. **Tests**: `createSeqTracker()` and `loadGuarded()` describe blocks
   added to `ralphman/tests/dom.test.js` (5 loadGuarded cases incl. the
   onError error path and stale-failure skip). runs.test.js /
   chat.test.js stubs assert on rendered output, not fetch internals —
   no changes needed. Debug scratch files (tests/dbg*.js) deleted.

## Current state — COMPLETE

- Chat guard fix applied: `open` captures `const prev = state.selected`
  at entry and the guard is
  `() => state.selected !== prev && state.selected !== id` — stale only
  if the selection *changed* to another chat while the request was in
  flight (a plain switch away from the chat being opened stays current).
  Comment updated accordingly.
- `node tests/chat.test.js`: **80 passed, 0 failed**.
- `node tests/run-all.js`: **16/16 test files passed, RESULT: PASS**.
- `python run_tests.py` (repo root): **RESULT: PASS (js: PASS)**.

Goal fully achieved; committing.

## Files touched (uncommitted)

- ralphman/static/js/dom.js (helpers moved in + onError param)
- ralphman/static/js/board-helpers.js (helpers removed, header updated)
- ralphman/static/js/board-goal-dialog.js, board-pipeline.js (comments)
- ralphman/static/js/chat.js (open adopts loadGuarded)
- ralphman/static/js/runs.js (openRun/openIteration adopt loadGuarded)
- ralphman/tests/dom.test.js (new createSeqTracker/loadGuarded tests)