# Progress — Goal H6: innerHTML sweep

## Status: COMPLETE

## Item 1 — container wipes (`innerHTML = ""`)
Verified via grep: no `innerHTML = ""` wipes remain in `ralphman/static/js/`
(H1 already converted them all). Only remaining hits were the two
constructor template sites, a comment in dom.js, and vendor code
(purify.min.js — untouched).

## Item 2 — constructor template assignments
Chose option (b): added `setTemplate(shadowRoot, template)` to `dom.js`
(the single place view code touches innerHTML) and adopted it in both
constructors:
- `confirm.js` `ConfirmDialogElement` constructor
- `tool-bubble.js` `ToolBubbleElement` constructor
Both sites carry a comment noting the markup is static/trusted and that
dom.js loads before them (script order in `partials/foot.html`).

## Tests
- `dom.test.js`: added a `setTemplate()` describe block (template lands
  in the shadow root; previous content replaced).
- `load.js`: exports `setTemplate` to test contexts.
- Full suite: `python run_tests.py` → 17/17 test files passed, RESULT: PASS.

## Definition of done
No `innerHTML` writes remain in `ralphman/static/js/` outside `dom.js`
(verified by grep, excluding vendor). Suite green.