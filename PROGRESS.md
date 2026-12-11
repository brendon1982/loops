# CS2: extract chat-list.js — DONE

## What was done

- Created `ralphman/static/js/chat-list.js` exposing the factory
  `createChatListModule(deps)` (factory style, documented at the top of
  the file). Deps: `{ el, state, api, refresh, setMessage, renderList,
  open, remove }`.
  - `open`/`remove` were added beyond the goal's listed deps because
    `buildChatItem`'s click handlers call them (they live in chat.js);
    passed by reference, resolved at click time.
  - `state` is passed by reference; `state.dragging` stays in chat.js's
    state object (not duplicated).
  - The keyed dom.js `renderList` is captured at top level as
    `domRenderList` in chat-list.js (the `renderList` dep shadows the
    global inside the factory — same discipline as the old alias in
    chat.js).
- Moved from chat.js into chat-list.js verbatim: `renderList` (as
  `renderListItems`, returned as `renderList`), `buildChatItem`,
  `updateListItemTitle`, all DnD handlers (`onChatDragStart`,
  `onChatDragEnd`, `onChatDragOver`, `onChatDragLeave`,
  `clearDropIndicator`, `onChatDrop`, `chatItemFromEvent`),
  `reorderChat` (goal 77/78 comments included), and the drag wiring
  exposed as `wireList()`.
- chat.js: constructs the list module after `setMessage`/`renderList`
  are defined; its `renderList()` delegates to `list.renderList()`;
  `wire()` calls `list.wireList()`; the `chat_updated` handler calls
  `list.updateListItemTitle`. The old `domRenderList` alias at the top
  of chat.js was removed (no longer needed there).
- Load order: `chat-list.js` added after `chat-helpers.js` and before
  `chat.js` in `ralphman/static/partials/foot.html` and in
  `ralphman/tests/load.js`; `createChatListModule` added to the
  `__exports` list.

## Verification

- `node tests/chat.test.js`: 85 passed, 0 failed (no test edits).
- Full suite `python run_tests.py`: VERDICT: PASS (python 1524 tests,
  js 18 files, 0 failed).

## Gotchas for future iterations

- The `renderList` dep name shadows dom.js's global keyed `renderList`
  inside the factory — the keyed call must go through the top-level
  `domRenderList` alias in chat-list.js.
- CS3/CS4 (stream wiring, message rendering) still live in chat.js.