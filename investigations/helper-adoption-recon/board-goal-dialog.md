# board-goal-dialog.js — helper adoption findings

## Summary
Mostly a model adopter already (wireTabs, loadGuarded, renderList,
renderEmpty, createSeqTracker, isAtBottom/scrollBottom, setHidden in
sync). Four small leftovers: two `innerHTML = ""` clears, a hand-rolled
`" · "` meta line, and a `title || fallback` near-dup of `displayName`.
Effort: trivial.

## Opportunities
- **Location**: `renderFilteredEvents` (~L104), `sync` (~L544–545).
  **What it does now**: `el.goalEvents.innerHTML = ""`,
  `el.goalEvents.innerHTML = ""`, `el.goalHistory.innerHTML = ""`.
  **Helper that fits**: `clear(container)` — same file already uses
  `clear()` elsewhere (renderIterationRail, renderGoalBody, sync's
  detail blocks). Pure consistency.
  **Risk/effort**: trivial.
- **Location**: `renderGoalComments` (~L439).
  **What it does now**: `text: (comment.author || "?") + " \u00b7 " + formatDate(comment.created)` — hand-rolled meta line.
  **Helper that fits**: `metaLine(comment.author || "?", formatDate(comment.created))`.
  **Risk/effort**: trivial.
- **Location**: `open` (~L571: `card.title || "Goal"`), `renderGoalEditForm`
  (~L601: `goal.title || card.title || ""`).
  **What it does now**: title-with-fallback pattern.
  **Helper that fits**: `displayName` is close but its fallback is
  `"(untitled)"`, not `"Goal"`/`""` — do **not** adopt; the fallbacks
  are deliberate dialog copy. Listed here so future goals don't
  re-litigate.
  **Risk/effort**: n/a (non-candidate).

## Non-candidates
- `iterationEntryText` (~L152) already uses `metaLine` + `formatDurationSeconds` — done.
- `renderGoalPrompt` (~L303) uses `removeAttribute("open")` on a native
  `<details>`; `setHidden`/`makeToggle` don't apply to `<details>` open state.
- `renderGoalTags`/`renderGoalLinks` (~L313/L395) build chips/rows with
  `document.createElement` + `textNode`; converting to `h()` is possible
  but the rows carry dataset/click wiring that `h()` supports — cosmetic
  only, group with the h() sweep goal if desired.

## Suggested goal slice
Group the `clear()` + `metaLine` cleanups with the dom.js consistency
sweep (the first slice in INDEX.md).