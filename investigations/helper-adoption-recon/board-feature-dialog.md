# board-feature-dialog.js — helper adoption findings

## Summary
Clean adopter: `setHidden`, `clear`, `renderEmpty`, `renderList`,
`buildGoalRow`, `setMessage` all used correctly. One near-duplicate
edit-form pair with board-goal-dialog worth noting; no real work here.
Effort: none.

## Opportunities
- **Location**: `renderEditForm` (~L109) + `saveEdit` (~L122) vs
  board-goal-dialog's `renderGoalEditForm` (~L595) + `saveEdit` (~L608).
  **What it does now**: near-identical shape — setHidden the form,
  seed title/description inputs, validate non-empty title with
  `setMessage(..., "error")`, PUT, clear flag, update dialog title,
  `setMessage("")`, refresh.
  **Helper that fits**: none exists; a shared `wireEditForm` helper
  would be **new helper needed** and the two forms differ enough
  (goal has a third textarea with title+body join logic) that the
  abstraction would be thin.
  **Risk/effort**: needs-design; recommend leaving as-is.

## Non-candidates
- `renderDescription` (~L97) hides-when-empty via `setHidden` — already
  the helper pattern.
- `buildDialogGoalRow` (~L161) is a thin options wrapper over
  `buildGoalRow` — correct usage, not duplication.
- `render(feature)` (~L78) sets `feature.title || "Feature"` — deliberate
  fallback copy, not a `displayName` candidate.

## Suggested goal slice
Nothing to schedule; the edit-form near-dup is explicitly deferred.