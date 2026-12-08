# Progress

## Goal
Add ARIA semantics to the confirm modal, clickable list items, and nav
buttons in the RalphMan frontend.

## Done this iteration
- `static/index.html`: confirm modal now has `role="dialog"`,
  `aria-modal="true"`, `aria-labelledby="confirm-message"`.
- `static/js/confirm.js`: on open, remembers `document.activeElement` as
  the opener and focuses `#confirm-ok`; on close (confirm, cancel, or
  backdrop click) focus returns to the stored opener.
- `static/js/goals.js`, `chat.js`, `runs.js`: list items now render a real
  `<button class="item-button">` inside each `<li>` (chat delete button
  stays a direct `<li>` child). Click handlers moved to the button.
  Iteration list items in runs.js also converted.
- `static/css/components.css`: added `.item-list li .item-button` styles
  (transparent full-row button, focus-visible outline) so the `<li>` keeps
  padding/hover/`.selected` styling.
- `tests/harness.js`: added `focus()`/`focused` to FakeElement,
  `activeElement` to buildDom, and made `click()` bubble to ancestors
  (shared event object with `stopPropagation`).
- Tests updated/added: confirm.test.js (ARIA attributes, focus on open,
  focus restore on confirm/cancel), goals/chat/runs tests (button markup,
  activation via button, `.selected` on li); existing li-click tests now
  pass via bubbling.

## Current state (goal complete)
- Added `get/set className` accessor to `FakeElement` in `tests/harness.js`
  (syncs with `classList`), fixing the latent gap where `el.className = ...`
  assignments were silently dropped.
- Updated remaining tests that clicked the `<li>` directly to click the
  inner item `<button>` instead (goals.test.js x2, chat.test.js x10,
  runs.test.js x14) — matching the new markup where the click handler
  lives on the button.
- `node tests/run-all.js`: **9/9 test files passed** (chat 19, confirm 9,
  current-loop 10, feeder 7, goals 15, main 3, nav 11, runs 20,
  settings 16 — all green).

## Acceptance criteria verified
- Confirm modal: `role="dialog"`, `aria-modal="true"`,
  `aria-labelledby="confirm-message"` in index.html; focus moves to
  `#confirm-ok` on open and returns to the opener on close (confirm.js).
- Goal/chat/run list items render real `<button class="item-button">`
  inside each `<li>` — keyboard-focusable, Enter/Space activatable
  (native button behavior); `.selected` styling stays on the `<li>`.
- Full test suite green.