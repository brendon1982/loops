# main.js — helper adoption findings

## Summary
Bootstrap only: constructs services, iterates the view registry, wires
nav and intervals. Uses `document.getElementById`/`querySelectorAll`
directly instead of `byId`, but only twice and at boot before any view
exists. Effort: none.

## Opportunities
- **Location**: nav construction (~L44–47):
  `document.getElementById(entry.meta.viewId)` and
  `document.querySelectorAll("nav.side-nav button")`.
  **What it does now**: raw DOM lookups.
  **Helper that fits**: `byId(entry.meta.viewId)` for the first;
  `querySelectorAll` has no helper (and `byId` doesn't fit the button
  list). Marginal consistency gain only.
  **Risk/effort**: trivial; optional.

## Non-candidates
- The registry iteration loops: bootstrap logic, no helper match.
- `pagehide` listener: lifecycle, no match.

## Suggested goal slice
Nothing required; the `byId` swap can ride the dom.js consistency
sweep if touched anyway.