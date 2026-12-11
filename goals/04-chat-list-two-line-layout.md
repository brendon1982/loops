# Goal 4: Chat list two-line layout — name on top, date below right-aligned

In the chat list, the date/time currently sits on the same row as the
chat name and takes more horizontal space than the name itself.
Restructure each chat list item into a two-line layout: the chat name
on the first line (left-aligned), the date on the second line in small
text, right-aligned up against the Delete button.

## Context — the current layout

- `static/js/chat.js::renderList()` builds each `<li>`: an
  `.item-button` containing a `.chat-item-title` span and a `.meta`
  span (the formatted date), plus a separate `.chat-delete` button
  outside the item button.
- `static/css/lists.css` styles `.item-list li .item-button` as a
  horizontal flex row (`justify-content: space-between`), and
  `.item-list .meta` as small muted text (`font-size: 0.75rem`).
- `static/css/chat.css` has `.chat-item-title { flex: 1; ... }` and
  `.chat-delete { margin-left: 8px; }`.
- The Delete button is tall enough that there is vertical room for a
  second line in each row.

## What to build

Restructure the chat list item into two lines:

1. **First line**: the chat name, left-aligned, ellipsised if too long
   (keep the existing `text-overflow: ellipsis` behaviour).
2. **Second line**: the date in small muted text (reuse the existing
   `.meta` styling), **right-aligned** so it sits up against the
   Delete button on the right edge of the row.
3. The Delete button stays where it is (right side of the row,
   vertically centred or top-aligned as it reads best); the date must
   line up against it without overlapping.

Implementation notes (pick whatever fits the existing CSS discipline —
selectors no deeper than two levels, no `!important`):

- The name + date stack can be a column flex container inside the
  `.item-button` (the button keeps its full-row click target and
  keyboard focusability), with the Delete button remaining a sibling.
- The date's right alignment should be relative to the row's right
  edge (accounting for the Delete button's width + gap), not merely
  right-aligned inside a shrunken column — check how it reads with a
  wide Delete button.
- Keep the `.selected` / hover styling and the existing list spacing
  intact; rows will grow slightly taller, which is expected.

## Constraints

- Chat-list-only change: do not restyle other `.item-list` consumers
  (goals list, runs list, etc.) — if a shared rule must change, scope
  it to the chat list (e.g. a chat-list-specific class on the `<ul>`
  or `<li>`).
- Keep the item a real `<button>` inside the `<li>` (keyboard
  focusability contract).
- No JS behaviour changes beyond the DOM structure of the item
  (click-to-open, Delete handler, and the goal 1 `chat_updated` title
  update must keep working — the title span should remain the element
  the rename handler updates).

## Tests

- JS harness test (`ralphman/tests/chat.test.js`): the rendered chat
  item contains the title and the date as separate elements in the
  expected two-line structure, and a `chat_updated` event still
  updates the title element.
- Visual check: rows render correctly with a long chat name
  (ellipsis), a short name, and the selected state.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] Each chat list row shows the chat name on the first line and
      the date in small text on the second line.
- [ ] The date is right-aligned against the Delete button; the name
      is left-aligned.
- [ ] Long names ellipsise; click-to-open, Delete, and the rename
      update all still work.
- [ ] All existing tests pass.