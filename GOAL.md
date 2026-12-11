# Goal 74: Consolidate shared board helpers in board-helpers.js

Depends on goals 72 and 73 (format.js and the dom.js helpers exist;
`truncate`/`formatDate`/`textNode`/`isAtBottom`/`scrollBottom` have
moved out of board-helpers.js).

## Context

`ralphman/static/js/board-helpers.js` is the shared scope for the
board view modules (loaded before board.js and the dialog modules).
The refactor audit found board-specific duplication that belongs
here: constants and builders copy-pasted across board.js,
board-goal-dialog.js, board-feature-dialog.js and board-pipeline.js,
plus repeated in-module patterns.

## What to build

1. **`GOAL_COLUMN_LABELS`** — one constant here (the map currently
   defined identically in `board.js` ~line 103,
   `board-goal-dialog.js` ~line 37 and `board-feature-dialog.js`
   ~line 44). Delete the three local copies.

2. **`buildGoalRow(goal, options)`** — shared keyed-row builder
   (title span, column span, failed indicator, `update()` mutating
   className/title/column/failed). Currently near-identical in
   `board.js` (~line 398) and `board-feature-dialog.js` (~line 168).
   `options` carries the view-specific extras: board.js passes a
   row-click handler (open the goal dialog); board-feature-dialog.js
   passes the Open/Move buttons and the moveButton visibility rule.
   Both call sites keep their `{ key, node, update }` renderList
   contract.

3. **`buildHistoryRow(row, labels)`** — move from `board.js`
   (~line 613) to board-helpers.js. Delete the `boardHelpers`
   hand-off: board.js stops passing it down to the pipeline and goal
   dialog modules, which read it as a shared global (like they
   already do for `textNode`/`clear`/`renderList`). Update the
   stale comments in board.js and both dialog modules that say the
   builder "stays in board.js".

4. **`eventLabel(event)`** — new: the `"iter N · step M"` label
   string, currently built identically in `buildEventWrapper`
   (~line 154) and `buildCollapsible` (~line 233) of
   board-helpers.js.

5. **Seq-dedupe helper** — unify the "seenSeqs Set + lastSeq +
   skip-if-seen + track-max" pattern. A small `SeqTracker` object
   (or `dedupeBySeq(tracker, event)` returning true when the event
   should be processed) adopted in:
   - `board-goal-dialog.js` `appendEvent` (~line 83) and
     `renderEvents` seeding loop (~line 115);
   - `board-pipeline.js` `appendPipelineEvent` (~line 346) — the
     per-step `{ loaded, seenSeqs, lastSeq }` state becomes a
     tracker;
   - `chat.js` (~line 288) — the message dedupe.

6. **`loadGuarded(fetcher, apply, isStale)`** — unify the three
   near-identical `loadGoalDetailTags` / `loadGoalDetailLinks` /
   `loadGoalDetailComments` functions in `board-goal-dialog.js`
   (~lines 508–545): fetch → stale-check against
   `shared.getSelectedGoal()` → set state → render, with the same
   catch. Optionally adopt for `loadGoalIterations` if the shape
   fits without contortion.

7. **`wireTabs({ tabs, onSelect })`** — unify the tab-switching
   pattern in `board-goal-dialog.js` `setGoalTab` (~line 256) and
   `board-pipeline.js` `setFeatureTab` (~line 499): toggle
   `.active` on the tab buttons and `hidden` on the panels for the
   selected tab, then run the tab-specific side effects (history
   load / detail extras load) via `onSelect`.

8. **`displayName(x)`** — `x.title || "(untitled)"` helper; adopt
   at the five `"(untitled)"` sites in board.js,
   board-feature-dialog.js and board-pipeline.js.

## Constraints

- board-helpers.js stays a plain classic script (top-level function
  declarations / consts, shared global scope); no modules.
- The renderList keyed contract in dom.js is unchanged.
- Behaviour identical at every call site (same classes, same
  strings, same stale-guard semantics).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- GOAL_COLUMN_LABELS, buildGoalRow, buildHistoryRow, eventLabel,
  the seq tracker, loadGuarded, wireTabs and displayName each exist
  exactly once; the boardHelpers bag in board.js is reduced to what
  genuinely still needs handing over (ideally nothing); board tests
  pass and the full suite is green.