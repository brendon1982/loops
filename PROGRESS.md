# Progress — Goal 70: Chat reorder API endpoint

## Done

- **Route** (`ralphman/chat_api.py`): new `reorder_chat(chat_id, position)`
  helper validates `position` is a number (bool rejected → ValueError → 400),
  writes via `ChatStore.reorder_chat` (ChatNotFoundError → 404), publishes
  `chat_reordered` `{"chatId", "position"}` on the chat's bus channel
  (same publish helper as the rename flow), and returns the updated record.
  `handle_chats_post` gained a `.../position` branch matching the existing
  path-matching style; `server.py` already dispatches all `/api/chats/...`
  POSTs to `handle_chats_post`, so no server change was needed.
- **Client** (`ralphman/static/js/api.js`): `reorderChat(id, position)`
  POSTs `{position}` to `/api/chats/<id>/position`, following the existing
  method style.
- **Tests** (`ralphman/tests/test_chat_endpoints.py`): reorder success
  (updated record returned, `list_chats` reflects new order, `chat_reordered`
  event published on the chat channel), non-numeric position → 400, missing
  position → 400, unknown chat id → 404.

## Verification

- `python -m unittest tests.test_chat_endpoints -v` — 23/23 pass.
- `python run_tests.py` — 15/15 test files pass (RESULT: PASS, js: PASS).