# board.js — helper adoption findings

## Summary
board.js is the refactor's primary consumer and its adoptions are
complete (h(), renderList, buildGoalRow, displayName, truncate,
setMessage, setHidden, GOAL_COLUMN_LABELS all in use). Remaining
findings: the hand-rolled multi-container keyed reconcile in
renderBoard (a near-duplication of dom.js renderList's algorithm),
hand-rolled hidden toggles in buildFeatureCard's update, and a
goalSummary that could use metaLine-style joining (it does not — see
non-candidates).

## Opportunities
- **Location**: `renderBoard` (~L225-275).
- **What it does now**: hand-rolls the renderList reconcile algorithm
  (pool Map, _domKey/_domData/_domUpdate stamps, anchor insertion,
  stale removal) because the five columns are separate containers and
  renderList only reconciles one container.
- **Helper that fits**: near-duplication of `renderList` (dom.js
  ~L52-84). A multi-container variant — e.g.
  `renderListInto({containers, items, keyFn, buildItem, placeFn})` or a
  `containerOf(item)` option on renderList ("new helper needed") —
  would remove ~40 lines of duplicated reconcile logic and keep the
  _domKey contract in one place.
- **Risk/effort**: needs-design but contained; the algorithm is
  subtle (anchor ordering across containers) and tested. Medium.

- **Location**: `buildFeatureCard` update (~L322-337):
  `attention.hidden = ...`, `desc.hidden = ...`, `roundLine.hidden = ...`,
  `stop.hidden = ...`.
- **What it does now**: hand-rolled hidden toggles (4 sites).
- **Helper that fits**: `setHidden(node, bool)` (dom.js). board.js
  already uses setHidden elsewhere (setRunning ~L638), so this is a
  missed-adoption consistency item.
- **Risk/effort**: trivial.

- **Location**: `buildFeatureCard` (~L277-343) outer div + child loop.
- **What it does now**: `document.createElement("div")` + className +
  dataset + a for-loop appendChild of seven h()-built children.
- **Helper that fits**: `h()` for the outer div and the child list
  (`h("div", {class, dataset, draggable, on}, title, attention, ...)`).
  The update() closure keeps refs — fine.
- **Risk/effort**: trivial cosmetic churn.

- **Location**: `renderSystem` (~L442-455):
  `el.systemStatus.classList.toggle("running", running)`.
- **What it does now**: class toggle — no helper match (setHidden is
  for hidden). Fine as-is.

## Non-candidates
- `goalSummary` (~L345-360): joins with ", " not " · " — metaLine does
  not fit; the count/label logic is board-specific.
- `roundCount` (~L362-368): board data shape, one-off.
- Drag-and-drop handlers (~L376-430): board-specific column semantics;
  chat.js mirrors the pattern but the position math differs (see
  chat.md non-candidates).
- `findFeature`/`findGoalCard` (~L200, ~L457): board state shape.
- `RUNNING_KINDS`/`TERMINAL_KINDS` (~L608-630): board event kinds;
  runs.js has no equivalent need.
- `refreshSystem`/`startSystem`/`stopSystem` (~L470-513): API flows,
  no helper match.

## Suggested goal slice
The trivial items (setHidden sweep, h() on buildFeatureCard) ride the
consistency/cosmetic goals. The multi-container renderList variant is
its own small needs-design goal — valuable because it de-duplicates the
subtlest algorithm in the codebase.