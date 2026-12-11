# Goal 1: Chat rename propagation — shared rename helper + chat_updated SSE event + UI update

Chats get renamed by the auto-classifier (goal 2) and by the
`chat_rename` tool (goal 3), but there is currently no way for a
rename to reach the UI: `ChatStore.rename_chat()` exists in
`ralphman/chats.py` but nothing calls it outside tests, there is no
event for it, and the frontend has no handler. This goal builds the
propagation path both rename sources will share.

## Context — the problem

- `ralphman/chats.py::ChatStore.rename_chat(chat_id, title)` is
  implemented (including `_flush_now()`), but no production code path
  calls it.
- The event bus (`ralphman/events.py`) has no chat-rename event type.
  The board already has the exact pattern to mirror:
  `board_api._publish_board("card_updated", {"card": card})` publishes
  on the board channel and `static/js/board.js` reconciles on receipt.
- The frontend (`static/js/events.js` `KNOWN_EVENTS`,
  `static/js/chat.js`) has no rename handling; the chat list item
  title and the selected chat's header (`el.chatTitle`) only update on
  a full refresh / chat open.

## What to build

1. **Shared rename helper**: a small function (e.g. in
   `ralphman/chat_api.py`, or a new `ralphman/chat_rename.py` if that
   reads cleaner) that does `store.rename_chat(chat_id, title)` and
   then publishes a `chat_updated` event on the chat's bus channel
   with the updated chat record (at minimum `{"chatId": ..., "title": ...}`).
   Both the classifier (goal 2) and the `chat_rename` tool (goal 3)
   must go through this helper so the two paths cannot drift.

2. **SSE event type**: add `chat_updated` to the chat event vocabulary.
   The event is published on the chat's own channel (the same channel
   `message` / `turn_completed` events use), so only subscribers of
   that chat see it.

3. **UI handling** (`static/js/events.js`, `static/js/chat.js`):
   - Add `chat_updated` to `KNOWN_EVENTS`.
   - On receipt: update the matching chat list item's title in place
     (no full re-render needed, but a `refresh()` is acceptable if
     simpler), and if it is the selected chat, update `el.chatTitle`.
     The update should be smooth — no flicker, no scroll jump.

## Constraints

- **No HTTP route.** Renames originate server-side (classifier, tool);
  the UI only receives. Do not add `PUT /api/chats/<id>` or similar.
- Do not change `ChatStore.rename_chat()` semantics.
- Follow the existing event-publishing pattern from `board_api.py`
  and the existing reconciliation style in `static/js/chat.js`.

## Tests

- A test that the helper renames the chat in the store AND publishes
  `chat_updated` on the chat channel with the new title.
- JS harness tests (`ralphman/tests/events.test.js`, `chat.test.js`):
  a `chat_updated` event updates the list item title, and updates the
  selected chat's header when it matches.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] A rename performed through the shared helper is visible in the
      UI within one event cycle, for both the list and the open chat.
- [ ] No HTTP rename route exists.
- [ ] All existing tests pass.