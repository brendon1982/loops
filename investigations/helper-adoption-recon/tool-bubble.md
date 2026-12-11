# tool-bubble.js — helper adoption findings

## Summary
The refactor already absorbed its `truncateText` into format.js's
`truncate` (used at ~L186). The custom element's hidden/aria-expanded
wiring looks like `makeToggle`/`setHidden` territory but is shadow-DOM
and event-dispatching — not adoptable. One cross-module near-dup: the
tool-call summary/detail formatting could serve runs.js/chat.js
already (it does) but `parseUsage`-style sharing is moot here.
Effort: none.

## Opportunities
- **Location**: `expanded` setter (~L118–123).
  **What it does now**: `this._detail.hidden = !this._expanded;` plus
  `setAttribute("aria-expanded", ...)`.
  **Helper that fits**: `setHidden` would cover the hidden line, but
  the element lives in shadow DOM and must also dispatch a "toggle"
  CustomEvent — `makeToggle`/`setHidden` operate on light-DOM nodes
  and carry no event contract. Adopting would churn for no gain.
  **Risk/effort**: n/a — recorded as a deliberate non-candidate.

## Non-candidates
- `normalizeToolCall` (~L151) / `toolCallHint` (~L166) /
  `toolCallSummary` (~L183) / `toolCallDetail` (~L190): these ARE the
  shared helpers for chat.js and runs.js — the extraction already
  happened; nothing to adopt.
- `truncate` usage (~L186): already the format.js helper (the old
  local `truncateText` is gone).
- Shadow-DOM template `innerHTML` (~L80): static template string, not
  a `clear()`/`h()` candidate.

## Suggested goal slice
Nothing to schedule.