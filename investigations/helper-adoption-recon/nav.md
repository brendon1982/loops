# nav.js — helper adoption findings

## Summary
View switching via `toggleAttribute("hidden", ...)` — superficially a
`setHidden` match, but the loop form is clearer than N setHidden calls
and the semantics (toggle vs set) differ. One tiny consistency note.
Effort: none.

## Opportunities
- **Location**: `show` (~L27): `el.views[name].toggleAttribute("hidden",
  name !== view)`.
  **What it does now**: toggles the hidden attribute per view in a loop.
  **Helper that fits**: `setHidden(el.views[name], name !== view)` would
  work but adds no clarity over `toggleAttribute`; the loop is fine.
  Recorded so future goals don't churn it.
  **Risk/effort**: n/a.

## Non-candidates
- `aria-current` set/remove (~L33–37): nav-specific a11y, not
  `makeToggle` (no body/trigger pair).
- `location.hash` / `data-active-view` exposure (~L40–45): deep-link
  logic, no helper match.
- `viewFromHash` (~L62): URL parsing, one-off.

## Suggested goal slice
Nothing.