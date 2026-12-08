# Goal

Add ARIA semantics to the interactive patterns in the RalphMan frontend:
the confirm modal, the clickable list items, and the nav buttons.

## Background (already investigated — do not re-investigate)

The frontend is plain HTML/CSS/JS (`ralphman/static/index.html`, `js/`).
Current gaps:

1. **Confirm modal** (`#confirm-overlay` / `.modal` in `index.html`,
   controlled by `ralphman/static/js/confirm.js`): a plain div with no
   `role="dialog"`, no `aria-modal`, and no focus management — focus stays
   behind the overlay when it opens.
2. **Clickable list items**: goals (`#goal-list`), chats (`#chat-list`) and
   runs (`#run-list`) render `<li>` elements with click handlers attached in
   `goals.js`, `chat.js` and `runs.js`. They are not discoverable by
   keyboard or assistive tech and look non-interactive to agents.
3. **Nav buttons**: `nav.js` toggles only an `.active` class (the
   `aria-current` part is covered by goal 126; do not duplicate it here).

## Required changes

1. **`ralphman/static/index.html`**
   - Add `role="dialog"`, `aria-modal="true"` and
     `aria-labelledby="confirm-message"` to the confirm modal.
2. **`ralphman/static/js/confirm.js`**
   - When the modal opens, move focus to `#confirm-ok`; when it closes,
     return focus to the element that opened it (store it on open).
3. **`ralphman/static/js/goals.js`, `chat.js`, `runs.js`**
   - Render selectable list items as `<button>` elements inside the `<li>`
     (or give the `<li>` `role="button"` and `tabindex="0"` with Enter/Space
     handling — prefer real buttons). Keep the existing click behavior and
     the `.selected` styling working.
4. **`ralphman/tests/*.js`**
   - Update/extend tests for the new markup and focus behavior.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green.
- The confirm modal has `role="dialog"`, `aria-modal="true"`, and receives
  focus on open; focus returns to the opener on close.
- Goal, chat and run list items are keyboard-focusable and activatable with
  Enter/Space.
- Existing selection styling (`.selected`) still applies.
