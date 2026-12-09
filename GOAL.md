# Goal: Extract the confirmation dialogue into a `<confirm-dialog>` web component

The in-app confirmation dialogue (`ralphman/static/js/confirm.js`,
`ralphman/static/partials/modal.html`, `ralphman/static/css/modal.css`)
is the best candidate in the client for a native custom element: it is
self-contained, has no shared state with the rest of the app, and its
API is already a single function (`confirm.ask(message, options)` →
Promise). Converting it to a standard web component (custom element +
shadow DOM) proves the pattern on a low-risk piece before any wider
componentization.

## What to build

1. **A new custom element `<confirm-dialog>`** defined in
   `ralphman/static/js/confirm.js` (replace the current module, or add
   the element definition alongside it — the module factory can go away
   entirely if nothing else needs it).

   - The element owns its own markup and styles via **shadow DOM**:
     move the overlay/dialog markup from `partials/modal.html` into the
     element, and move `css/modal.css` into the shadow root (a `<style>`
     block or a linked stylesheet inside the shadow root). Delete
     `partials/modal.html` and `css/modal.css` once nothing references
     them.
   - Public API (keep the existing call sites' semantics):
     - `ask(message, options)` → `Promise<boolean>`. `options` keeps
       supporting `confirmLabel` (default "Delete"). Resolves `true`
       when confirmed, `false` when cancelled. A new `ask()` while one
       is pending cancels the previous one (resolves it `false`).
     - All current behaviour must be preserved: backdrop click cancels,
       Escape cancels, Tab/Shift+Tab focus trap inside the dialog,
       focus moves to the confirm button on open, focus returns to the
       opener element on close, `aria-modal`/`aria-labelledby` roles.
   - The element may expose `message` and `confirm-label` as
     attributes/properties, but `ask()` is the primary API — call sites
     must not need to know about attributes.

2. **Update the call sites.**

   - `main.js`: remove the `confirmOverlay`/`confirmMessage`/
     `confirmOk`/`confirmCancel` entries from the `el` map, remove the
     `createConfirmModule` wiring, and keep `deps.confirm` pointing at
     the element's `ask()` (the element instance can be created in
     `main.js` or found in the document — your call, but the `deps`
     shape must stay the same so `board.js`, `chat.js` and `goals.js`
     need no changes).
   - `index.html` partials: replace the `modal.html` partial include
     with a single `<confirm-dialog>` tag (or append the element from
     JS — pick one and be consistent).

3. **Styling.** The shadow root isolates the modal's styles from the
   rest of the app. Verify the modal still looks correct (overlay
   covers the viewport, dialog centred, danger button styled) — the
   overlay positioning rules in `modal.css` must be re-expressed inside
   the shadow root, including the `hidden`-attribute handling (a
   `[hidden]` rule inside the shadow root, since the host element's
   `hidden` state now controls visibility).

## Constraints

- Native web components only: `customElements.define`, shadow DOM, no
  libraries, no build step. The client is plain ES modules served
  statically.
- No behaviour change for users: same prompts, same labels, same
  keyboard/focus behaviour, same look.
- `board.js`, `chat.js`, `goals.js` call sites must not change (they
  consume `deps.confirm`).
- Keep the element small; no configuration framework, no slots beyond
  what the markup needs.

## Definition of done

- `<confirm-dialog>` is defined and used; `partials/modal.html` and
  `css/modal.css` are deleted (or reduced to nothing) and no dead
  references remain.
- `confirm.js` no longer exports the old module factory (or the file
  contains only the element definition).
- Manual check: delete a chat, a goal, and a board card — each shows
  the dialogue, Escape/backdrop/Cancel all cancel, confirm proceeds,
  focus returns to the triggering button.
- All existing tests pass (root suite and `ralphman` suite).
