# Progress

## Goal 4: Chat list two-line layout — DONE

### Changes

- `ralphman/static/js/chat.js` (`renderList()`): each chat item's
  `.item-button` now contains a `.chat-item-stack` column wrapper
  holding the `.chat-item-title` span (first line) and the `.meta`
  date span (second line). The Delete button remains a sibling of
  the item button inside the `<li>`. No behaviour changes: click-to-
  open, Delete handler, and `updateListItemTitle()` (which finds the
  `.chat-item-title` span via recursive `find`) all still work.
- `ralphman/static/css/chat.css`: new `.chat-item-stack` rule
  (`flex: 1; min-width: 0; display: flex; flex-direction: column;
  gap: 2px`), `.chat-item-title` keeps ellipsis behaviour
  (`overflow: hidden; text-overflow: ellipsis; white-space: nowrap`),
  and `.chat-item-stack .meta { align-self: flex-end; }` right-aligns
  the date against the row's right edge (the li's existing 0.5rem gap
  plus `.chat-delete`'s 8px margin keep it clear of the Delete
  button). Selectors stay at two levels; no `!important`; no shared
  `.item-list` rules touched, so other list consumers are unaffected.
- `ralphman/tests/chat.test.js`: new test "renders the title and the
  date as separate lines in the item" verifying the stack structure,
  title-first/date-second order, formatted (non-raw-epoch) date, and
  the Delete button as a sibling. Existing `chat_updated` tests
  confirm the rename handler still updates the title element.

### Verification

- `node ralphman/tests/run-all.js`: 11/11 test files passed
  (chat.test.js: 50 passed, 0 failed).
- `python run_tests.py`: exit 0 — all 59 Python modules PASS plus
  the JS suite.

### Notes

- Visual check: layout is a plain column flex stack; the date's
  right alignment is relative to the button's right edge, which the
  li's `gap: 0.5rem` keeps clear of the Delete button regardless of
  the button's width. Rows grow slightly taller (expected per goal).