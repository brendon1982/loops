# Progress — Goal 74: Consolidate shared board helpers in board-helpers.js

## Done (this iteration)

All eight items implemented; full suite green (`python run_tests.py`:
1445 python tests + 16/16 JS test files, 0 failures).

1. **GOAL_COLUMN_LABELS** — single const in board-helpers.js; the three
   local copies (board.js, board-goal-dialog.js, board-feature-dialog.js)
   deleted. REASON_LABELS also moved here (buildHistoryRow needs it).
2. **buildGoalRow(goal, options)** — shared keyed-row builder in
   board-helpers.js. Options: `onRowClick` (board.js opens the goal
   dialog), `onOpen`/`onMove`/`canMove` (feature dialog's Open/Move
   buttons + visibility rule). Both call sites keep the
   `{ key, node, update }` renderList contract.
3. **buildHistoryRow(row, labels)** — moved from board.js to
   board-helpers.js. The `boardHelpers` bag is gone from board.js and
   all three dialog modules (they read setMessage/buildEventNode/
   buildHistoryRow as shared globals). Stale comments updated.
4. **eventLabel(event)** — new; used by buildEventWrapper and
   buildCollapsible.
5. **createSeqTracker()** — `{ seenSeqs, lastSeq, reset(),
   shouldProcess(item) }`. Adopted in board-goal-dialog.js
   (appendEvent + renderEvents seeding + sync close), board-pipeline.js
   (per-step `{ loaded, tracker }` state) and chat.js (message dedupe).
6. **loadGuarded(fetcher, apply, isStale)** — adopted for
   loadGoalDetailTags/Links/Comments. loadGoalIterations deliberately
   NOT adopted (its selection-preservation logic doesn't fit the
   shape without contortion — allowed by the goal).
7. **wireTabs({ tabs, onSelect })** — adopted for setGoalTab
   (board-goal-dialog.js) and setFeatureTab (board-pipeline.js);
   side effects run via onSelect.
8. **displayName(x)** — adopted at all five "(untitled)" sites
   (board.js feature card title, board-pipeline.js attention block +
   proposal title; the two goal-row sites go through buildGoalRow).

## Verification

- `node tests/run-all.js` (from ralphman/): 16/16 files, 0 failed.
- `python run_tests.py` (from repo root): PASS (python + js).
- No test references the removed internals (boardHelpers, seenSeqs,
  lastSeq state fields); tests exercise behaviour only.

## Notes / decisions

- board-helpers.js stays a classic script; all new helpers are
  top-level function declarations / consts.
- Behaviour preserved: same classes, same strings, same stale-guard
  semantics (loadGuarded checks isStale before apply on both success
  and failure paths, matching the original try/catch shape).
- Changes are uncommitted (per loop rules, commit only at COMPLETE).