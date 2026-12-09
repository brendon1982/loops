# Progress

## Goal
Extract the confirmation dialogue into a `<confirm-dialog>` web component
(shadow DOM, `ask()` API), delete `partials/modal.html` and `css/modal.css`,
update `main.js`/`index.html`, keep all tests passing.

## Done (earlier iterations)
- `static/js/confirm.js` rewritten as a `ConfirmDialogElement` custom element
  (`customElements.define("confirm-dialog", ...)`). Shadow DOM holds the
  overlay/dialog markup (moved from `partials/modal.html`) and all styles
  (moved from `css/modal.css`, plus re-expressed button/`.danger` styles and
  a `[hidden] { display: none !important; }` rule). Public API:
  `ask(message, options)` → Promise<boolean> with `confirmLabel` option;
  backdrop/Escape/Tab-trap/focus-restore behaviour preserved. Test hook
  `createConfirmElement()` exported.
- Deleted `static/partials/modal.html` and `static/css/modal.css`; removed
  the `modal.css` `<link>` from `partials/head.html`.
- `index.html`: replaced the `modal.html` partial with a literal
  `<confirm-dialog></confirm-dialog>` tag.
- `main.js`: removed the four `confirm*` entries from the `el` map and the
  `createConfirmModule` wiring; `deps.confirm` delegates to
  `document.querySelector("confirm-dialog").ask(...)`. `board.js`, `chat.js`,
  `goals.js` untouched.
- `tests/harness.js` extended: `parseFragment`-based `innerHTML` parsing,
  `attachShadow`/`shadowRoot`/`upgradeWith`/subtree `getElementById`,
  exclusive `focus()`, shared custom-element registry, `doc.querySelector`,
  tag selectors with dashes. `tests/load.js` provides `HTMLElement`
  (= FakeElement) and the shared registry in the vm context.
- `tests/confirm.test.js` rewritten to drive the element via its shadow
  root (16 tests).
- Parser fixes: tag regex allows dashes and multi-line tags; `FakeElement`
  defaults the tag to `"div"`.

## Done this iteration
- **Root cause of the remaining failures found and fixed.** Two bugs:
  1. The parser fix from last iteration was already working — a fresh debug
     run showed `<confirm-dialog>` present in the tree with its shadow root.
  2. The real bug: `upgradeWith(ctor)` constructed the element class on a
     throwaway instance and *copied* its listeners/fields onto the document
     node. The constructor's arrow-function listeners (`() =>
     this._settle(true)` etc.) close over the throwaway instance, so clicks
     settled the wrong object (`_pending` never cleared on the node the
     tests held). **Fix:** `upgradeWith` now swaps identities — the
     constructed instance takes over the node's place in the parent's
     children array, tag name, classList, focus and `_ownerDocument`, and
     the old node is detached. `buildDom`'s upgrade walk applies the swap
     in place (updating parent children arrays and the `byId` map);
     `registry.upgrade` returns the (possibly swapped) node.
- **`tests/confirm.test.js`: 16/16 pass** (verified by running it).
- **`tests/board.test.js`**: setup now uses
  `confirmDialog = dom.querySelector("confirm-dialog")` and passes
  `confirm: (message, options) => confirmDialog.ask(message, options)`;
  all `confirm-overlay/ok/cancel/message` lookups replaced with
  shadow-root queries.
- **`tests/chat.test.js` and `tests/goals.test.js`**: same sed-style
  replacement of all `dom.getElementById("confirm-*")` lookups with
  `confirmDialog.shadowRoot` queries. **NOTE: their setup blocks still
  reference `confirmModule`/`ctx.createConfirmModule` and the four
  `confirm*` `el` entries — these edits were NOT yet applied** (the
  edit_file call failed on a non-unique match and only the sed pass ran).
- Deleted the temporary debug scripts (`tests/_dbg*.js`,
  `tests/_debug_confirm.js`).

## Done this iteration (final)
- `tests/chat.test.js` and `tests/goals.test.js` setup blocks finished:
  `confirmModule`/`ctx.createConfirmModule` wiring removed, four `confirm*`
  `el` entries deleted, `confirmDialog = dom.querySelector("confirm-dialog")`
  and `confirm: (message, options) => confirmDialog.ask(message, options)`
  passed to the module (mirrors board.test.js).
- `tests/css.test.js`: the modal.css assertion replaced with a check that
  confirm.js's shadow-root `<style>` block contains `[hidden] { display:
  none !important; }` and `.modal-overlay { display: flex; }`; the
  "confirm modal hidden in initial HTML" test now asserts the page contains
  `<confirm-dialog`.
- `tests/test_server.py`: both `id="confirm-overlay"` needles replaced with
  `<confirm-dialog`.
- Verified: `node ralphman/tests/run-all.js` → 11/11 files pass; root
  `python run_tests.py` → total PASS (tests, feeder, tools, ralphman, js).
- Grep confirms no remaining references to `modal.html`, `modal.css` or
  `createConfirmModule` (one explanatory comment only).

## Status
Goal complete. All definition-of-done items satisfied; committed.