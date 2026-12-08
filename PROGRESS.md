# Progress

## Done
- Added Escape handling and a focus trap to `ralphman/static/js/confirm.js`:
  - `wire()` now registers a document-level `keydown` listener.
  - `onKeydown`: when the modal is open, Escape cancels (same as Cancel,
    including focus restoration to the opener); Tab/Shift+Tab are trapped
    inside the modal via `trapTab()` cycling through focusable elements.
    When the modal is closed, keys are ignored.
  - `focusableElements()` queries the overlay for focusable nodes.
- Extended the test harness (`ralphman/tests/harness.js`):
  - `FakeElement.keydown(key, {shiftKey})` dispatches a bubbling keydown
    event up to the document.
  - `focus()`/`blur()` now update `doc.activeElement`.
  - `FakeElement.querySelectorAll` supports simple comma-separated
    selectors ("tag", ".class", "[attr]").
  - Elements are linked to their document (`_ownerDocument`).
- Added tests in `ralphman/tests/confirm.test.js`: Escape cancels, Escape
  restores opener focus, Escape is inert when closed, Tab/Shift+Tab wrap
  within the modal, and focus is pulled back in when it escapes.

## Verification
- `node ralphman/tests/confirm.test.js`: 15/15 passed.
- `node ralphman/tests/run-all.js`: 10/10 test files passed.

## Status
Goal complete.