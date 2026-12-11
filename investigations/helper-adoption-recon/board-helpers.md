# board-helpers.js — helper adoption findings

## Summary
board-helpers.js is the shared board scope and its helpers are adopted by
all three board consumers. The findings are (a) two internal leftovers
inside board-helpers itself (hand-rolled " · " joins, innerHTML-free but
verbose builders), and (b) cross-module candidates: `createSeqTracker`,
`loadGuarded` and `displayName` are used (or could be used) outside the
board, which argues for moving the generic ones to dom.js/format.js.

## Opportunities
- **Location**: `buildHistoryRow` (~L185-207).
- **What it does now**: hand-rolls the meta line:
  `line += " \u00b7 " + next.exit_status` / `" \u00b7 " + next.error`.
- **Helper that fits**: `metaLine(...parts)` (format.js) — build the
  base line and the optional parts, then `metaLine(base, exit, error)`.
- **Risk/effort**: trivial; pure string change, tests assert the exact
  joined text so keep the separator identical.

- **Location**: `buildGoalRow` (~L115-183) and `buildHistoryRow`
  (~L185-207) — createElement chains.
- **What it does now**: verbose createElement/className/appendChild.
- **Helper that fits**: `h()` (dom.js). board.js/board-pipeline.js
  already use the h() style; these two builders predate it.
- **Risk/effort**: small cosmetic churn; `buildGoalRow` keeps refs
  (title, column, failed, moveButton) for `update`, which h() supports
  fine.

- **Location**: `buildEventWrapper` (~L315-324), `buildCollapsible`
  (~L372-401).
- **What it does now**: createElement chains for wrapper/label/toggle/body.
- **Helper that fits**: `h()`. Same cosmetic sweep as above.
- **Risk/effort**: small.

- **Cross-module candidates**:
  - `createSeqTracker` (~L56): the doc comment says it is shared by the
    goal dialog, pipeline transcripts *and the chat message list* — and
    chat.js does use it (`state.seqTracker`). It has zero board
    dependencies; it belongs in dom.js (or a new shared-utils file), not
    board-helpers.js. Dependency direction today: chat.js →
    board-helpers.js is backwards (a view depending on the board scope).
  - `loadGuarded` (~L78): pure async control flow, no board
    dependencies. runs.js `openRun`/`openIteration` and chat.js
    `reconcile` hand-roll the same fetch→stale-check→apply→catch shape
    (see runs.md/chat.md). Candidate to move to dom.js (or format-
    adjacent utils) so non-board modules can adopt it sanely.
  - `displayName` (~L38): `title || "(untitled)"` — generic, but the
    "(untitled)" fallback text is board-specific; chat uses
    `title || "Chat"`, feature dialog `title || "Feature"`. Keep in
    board-helpers unless a parameterized `fallbackTitle(x, fallback)`
    is wanted ("new helper needed" — probably not worth it).
  - `setMessage` (~L209): board-specific by design (resolves
    #board-message); stays.

## Non-candidates
- `eventLabel` (~L44): board event shape (`iteration`/`step`); runs.js
  events use a different shape (`event`/`step`, no iteration) — do not
  force adoption there.
- `GOAL_COLUMN_LABELS`/`REASON_LABELS`: board domain data; correct home.
- `buildEventNode`/`noteText` kind switch: board event kinds only;
  runs.js has a parallel switch over *exported* event shapes (see
  runs.md) — merging them would conflate two schemas.
- `wireTabs`: already shared by both dialogs; nav.js view switching is
  different enough (aria-current, hash, body attribute) not to adopt.

## Suggested goal slice
"Move generic helpers out of board scope": relocate `createSeqTracker`
and `loadGuarded` to dom.js (load-order safe: dom.js loads first), then
adopt `loadGuarded` in runs.js/chat.js. The `h()`/`metaLine` cleanups
inside board-helpers ride with the board cosmetic sweep.