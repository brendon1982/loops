# runs.js — helper adoption findings

## Summary
runs.js (the Logs view) already uses renderList, clear, byId, truncate
and formatTokens. The big finding is the event-rendering block
(~L254-510): a large near-duplication of board-helpers' event builders
over a *different* event schema, plus several small dom.js adoptions
and a usage-readout near-duplication with chat.js.

## Opportunities
- **Location**: `renderRunList` empty branch (~L47-53),
  `renderRunListError` (~L91-97), `renderEvents` empty branches
  (~L444-451, ~L465-469).
- **What it does now**: `clear()` + hand-built `<li class="empty">`
  (and one `<li class="empty error">`).
- **Helper that fits**: `renderEmpty` emits `<pre>`; needs the
  list-item variant ("new helper needed", shared with chat.js/goals.js).
  `renderRunListError`'s severity variant argues the helper should take
  a class list, e.g. `renderEmptyItem(container, "empty error", msg)`.
- **Risk/effort**: small; CSS targets `.empty` in lists.

- **Location**: `openRun` (~L111/117), `openIteration` (~L193),
  `closeRun` (~L516), `buildIterationItem` update (~L172-175).
- **What it does now**: `el.runDetail.hidden = false` etc. hand-rolled.
- **Helper that fits**: `setHidden(node, bool)` (dom.js).
- **Risk/effort**: trivial.

- **Location**: `buildRunItem` (~L63-89), `buildIterationItem`
  (~L149-181), `buildEventBubble` (~L311-338), `buildCollapsible`
  (~L269-309), `buildUsageMeta` (~L340-353).
- **What it does now**: createElement chains.
- **Helper that fits**: `h()` (dom.js). buildEventBubble's head/kind/
  step spans are a clean h() conversion; buildCollapsible keeps refs
  (toggle glyph) for the toggle listener — still fine.
- **Risk/effort**: small cosmetic churn.

- **Location**: `buildEventNodes` (~L355-441) + `buildEventBubble` +
  `buildCollapsible` vs board-helpers `buildEventNode`/`buildEventWrapper`/
  `buildCollapsible`/`noteText`.
- **What it does now**: a ~90-line switch over exported-run event
  shapes (`event.event`, `event.step`, no iteration) producing the same
  kind labels ("Complete. ", "Blocked. ", "Iteration N started", the
  whole note-text table) as board-helpers' switch over goal-DB event
  shapes (`event.kind`, `event.iteration`, `event.payload`).
- **Helper that fits**: near-duplication, but the schemas genuinely
  differ (flat vs payload-nested, `event` vs `kind`, iteration present
  vs absent). A shared helper would need a normalizer
  (`{kind, iteration, step, payload}`) plus a shared note-text table —
  "new helper needed" (e.g. `eventText(kind, payload)` in a shared
  file). Worth it only if the two label tables are expected to drift
  together; today they are maintained in parallel by hand.
- **Risk/effort**: needs-design. The note-text strings are asserted in
  both views' tests; a shared table changes both test surfaces.

- **Location**: `buildUsageMeta` (~L340-353) vs chat.js
  `buildUsageReadout` (~L285-303).
- **What it does now**: duplicate OpenAI-usage parsing + formatTokens
  formatting (see chat.md).
- **Helper that fits**: shared `parseUsage(usage)` ("new helper
  needed", small; tool-bubble.js is the natural home).
- **Risk/effort**: small.

- **Location**: `openRun` (~L106-137) / `openIteration` (~L189-208).
- **What it does now**: fetch → apply → catch-shows-error, with no
  stale guard (selection changes are handled by re-render instead).
- **Helper that fits**: `loadGuarded(fetcher, apply, isStale)`
  (board-helpers.js) with `isStale = () => state.selectedRun !== id`.
  Requires relocating loadGuarded to dom.js first (board-helpers.md).
- **Risk/effort**: small; the error path differs (runs shows the error
  in the config pane, loadGuarded applies null) — adaptation needed.

- **Location**: `formatRunId` (~L99-104).
- **What it does now**: regex-formats a run-folder id as a date.
- **Helper that fits**: none — `formatDate` takes epoch seconds. Keep.

## Non-candidates
- `toolResultSummary` (~L254-266): runs-specific command/exit-code
  summary; deliberately local (see chat.md).
- `eventSearchText`/`eventMatchesFilter` (~L210-230): logs-view filter
  feature, no helper match.
- `formatEventBody` (~L479-511): export-format pretty-printing, one-off.
- `markSelectedIteration` (~L183-187): dataset-driven class toggle,
  fine as-is.
- `buildCollapsible` here vs board-helpers' same-named function: the
  name collision is confusing but the implementations serve different
  chrome (tool-bubble element + glyph vs plain pre); do not merge.

## Suggested goal slice
runs.js joins the "dom.js consistency sweep" (setHidden, clear,
renderEmptyItem) and the shared `parseUsage` goal. The event-label
table unification is its own needs-design goal — schedule it only if
the two label tables have actually drifted (check git history first).