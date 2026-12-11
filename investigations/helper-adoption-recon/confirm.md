# confirm.js — helper adoption findings

## Summary
Custom element with shadow DOM, focus trap and promise-based ask().
The hidden-attribute toggling (`_overlay.hidden = false/true`) looks
like `setHidden` but lives inside a shadow root with its own template
and `[hidden] { display:none !important }` contract. Effort: none.

## Opportunities
None worth taking.

## Non-candidates
- `_overlay.hidden = false` (~L118) / `= true` (~L160): shadow-DOM
  nodes from a template string; `setHidden` would work mechanically
  but the element deliberately owns its markup — adopting would couple
  a standalone custom element to dom.js load order for no gain.
- `root.innerHTML = CONFIRM_DIALOG_TEMPLATE` (~L88): static template,
  not a `clear()`/`h()` candidate.
- Focus-trap logic (`_trapTab`, `_focusableElements`): bespoke a11y,
  no helper match.

## Suggested goal slice
Nothing.