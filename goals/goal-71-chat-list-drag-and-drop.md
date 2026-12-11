# Goal 71: Drag-and-drop reordering of the chat list

Depends on goals 69 and 70 (position storage and the reorder API).

## Context

The chat list (`ralphman/static/partials/view-chat.html`:
`<ul id="chat-list">`, items built by `buildChatItem` in
`ralphman/static/js/chat.js`) is rendered through the keyed
`renderList` from `dom.js`, keyed by chat id — nodes survive
re-renders in place, so an in-flight drag is not destroyed by SSE
churn. The board already implements native HTML5 drag-and-drop in
`ralphman/static/js/board.js` (`draggable`, `dragstart`/`dragover`/
`drop`/`dragend`, `dataTransfer.effectAllowed = "move"`, a
`state.dragging` in-flight record, and a no-op when dropped back in
place) — reuse those patterns rather than inventing new ones.

## What to build

1. **Draggable items** (`chat.js`): set `draggable = true` on each
   chat `<li>` in `buildChatItem`; wire `dragstart`/`dragend`
   handlers that record `{ id }` in a module-level drag state (the
   chat list has no columns, so no `from` field is needed). Set
   `dataTransfer.effectAllowed = "move"` in `dragstart` exactly as
   board.js does.

2. **Drop targets and indicator**: on `dragover` over the list (or
   per-item), `preventDefault()` and set `dropEffect = "move"`; show
   a drop-indicator line between items at the hovered slot (a CSS
   class on the `<li>`, e.g. `.chat-drop-above`/`.chat-drop-below`,
   styled in `ralphman/static/css/chat.css` or `lists.css` following
   the existing conventions). Clear the indicator on `dragleave` and
   `dragend`.

3. **Reorder on drop only**: on `drop`, compute the new position as
   the midpoint between the neighbouring chats (or past-the-end when
   dropped at the bottom — mirror board.js's `endPosition`), then call
   `api.reorderChat(id, position)`. **No API call during the drag** —
   the reorder fires exactly once, on drop. Dropping a chat back in
   its own slot is a no-op (no call), matching board.js. On success,
   update `state.chats` locally (or refetch) and re-render; on error,
   show the message via the existing `setMessage` error path and
   refresh.

4. **Subscribe to `chat_reordered`** on the stream so a reorder from
   another tab/window reconciles the list (mirror the `chat_updated`
   subscription pattern in chat.js).

5. **Styling**: `cursor: grab` on draggable items (board.css already
   has `.board-card[draggable="true"] { cursor: grab; }` as the
   precedent); ensure the drag does not trigger the item's button
   click or the Delete button.

6. **Tests** (`ralphman/tests/chat.test.js`, following the
   drag-and-drop test style in `board-render.test.js` — dispatch
   synthetic `dragstart`/`dragover`/`drop` events via the harness's
   `listeners`):
   - chat items are draggable;
   - dragstart → dragover → drop on another slot calls
     `reorderChat` exactly once with a midpoint position;
   - dropping in the same slot makes no API call;
   - the drop indicator appears during dragover and clears on drop;
   - `chat_reordered` event reorders the list.

## Constraints

- Native HTML5 DnD only — no libraries, no pointer-event
  reimplementations.
- Do not change the keyed-render contract in dom.js.
- Keyboard reordering is explicitly out of scope.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Chat list items drag with standard native DnD affordances, a drop
  indicator shows the target slot, the reorder API fires once on drop
  (never mid-drag), same-slot drops are no-ops, and the list
  reconciles on `chat_reordered` — all covered by tests.