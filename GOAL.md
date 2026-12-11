# Goal CS2: extract chat-list.js (sidebar list + drag-and-drop)

Second goal of the chat.js split series (CS1–CS4). Depends on CS1
(chat-helpers.js exists with `sortChats`, `dropPosition`,
`setItemTitle`, `chatTitle` as parameterised globals).

This goal moves the chat **sidebar list and its drag-and-drop
reorder** out of chat.js into `ralphman/static/js/chat-list.js`.

## What to build

1. **Create `ralphman/static/js/chat-list.js`** exposing a factory
   `createChatListModule(deps)` (or a plain set of top-level functions
   — pick one and document it; the factory style matches the other
   view modules, the plain-function style matches board-helpers.js).
   Deps are explicit parameters, per the board-helpers convention:
   `{ el, state, api, refresh, setMessage, renderList }` — where
   `renderList` is the callback chat.js uses to re-render after a
   reorder (watch out: chat.js's local `renderList` shadows the
   global keyed `renderList` from dom.js; the existing `domRenderList`
   alias at the top of chat.js exists for exactly this reason — keep
   that discipline).
2. **Move into chat-list.js** (from inside createChatModule):
   - `renderList()` (the sidebar-list entry point), `buildChatItem`,
     `updateListItemTitle`.
   - All DnD handlers: `onChatDragStart`, `onChatDragEnd`,
     `onChatDragOver`, `onChatDragLeave`, `clearDropIndicator`,
     `onChatDrop`, and `chatItemFromEvent`.
   - `reorderChat(chatId, position)` (the optimistic-update +
     refresh-on-failure logic, goal 77/78 comments included).
   - The drag wiring that `wire()` currently does on `el.chatList`
     (dragover/dragleave/drop listeners) — expose it as e.g.
     `wireList()` so chat.js's `wire()` calls it.
   - The `state.dragging` field stays in chat.js's `state` object
     (shared state object passed by reference — do not duplicate it).
3. **chat.js** keeps: state, `refresh`, `syncPanels`, `open`,
   `create`, `remove`, `send`, `stop`, `wireStream`, message
   rendering, and the `registerView` call. Its `wire()` calls the
   list module's wiring; its `refresh()` calls the list module's
   `renderList`.
4. **Load order**: add `<script src="js/chat-list.js"></script>` to
   `ralphman/static/partials/foot.html` after chat-helpers.js and
   before chat.js; add `"chat-list.js"` to the file list in
   `ralphman/tests/load.js` in the same position. If the factory is
   not reachable from tests, add `createChatListModule` to the
   `__exports` list in load.js.

## Constraints

- No behaviour changes: keyed rendering by chat id, in-place title
  updates, drop-indicator classes, midpoint position maths, and the
  fire-once-on-drop reorder discipline must all survive verbatim.
- Do not move the stream wiring or message rendering (CS3/CS4).
- Full test suite must pass (`python run_tests.py`) — chat.test.js
  covers list rendering, rename propagation, reorder propagation and
  DnD heavily; it must not need edits.

## Definition of done

- chat-list.js exists; chat.js no longer defines the list/DnD
  functions; behaviour identical.
- foot.html and tests/load.js updated.
- Full test suite passes.
- PROGRESS.md updated; commit with message starting "CS2:".