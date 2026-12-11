# Goal 70: Chat reorder API endpoint

Depends on goal 69 (the `chats.position` column, `list_chats` ordering,
and `ChatStore.reorder_chat`).

## Context

The board exposes reordering through its move endpoint
(`ralphman/board_api.py`: same-column → `store.reorder`, cross-column →
`store.move_card`, then a `_publish_board` SSE event). The chat API
(`ralphman/chat_api.py`, routes dispatched from `ralphman/server.py`)
currently has GET/POST/DELETE on `/api/chats` and `/api/chats/<id>/...`
but no reorder route.

## What to build

1. **Route**: `POST /api/chats/<id>/position` with JSON body
   `{"position": <number>}`.
   - Wire it in `ralphman/server.py`'s POST dispatch alongside the
     existing `/api/chats/.../messages` and `.../stop` branches
     (follow the existing path-matching style exactly).
   - Handler in `ralphman/chat_api.py`: parse the body, validate
     `position` is a number (raise the existing ValueError → 400 path
     for bad input), call `reorder_chat`, return the updated chat
     record as JSON. Unknown chat id → the existing 404 path.
   - Publish an SSE event `chat_reordered` with `{"chatId": ...,
     "position": ...}` on the chat channel after a successful reorder
     (mirror how `card_moved` is published in board_api.py; the chat
     stream plumbing in `chat_api.py`/`events.py` already exists —
     reuse the same publish helper the rename flow uses).

2. **Client API** (`ralphman/static/js/api.js`): add a
   `reorderChat(id, position)` method following the existing method
   style (POST JSON, throw on error).

3. **Tests** (`ralphman/tests/test_chat_endpoints.py`):
   - reorder success: POST returns the updated record, `list_chats`
     reflects the new order, and a `chat_reordered` event was
     published;
   - non-numeric/missing position → 400;
   - unknown chat id → 404.

## Constraints

- No schema changes (goal 69 owns those).
- Do not change existing chat endpoints' contracts.
- The SSE event is additive; existing events and channels are
  untouched.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `POST /api/chats/<id>/position` reorders a chat, validates input,
  returns the updated record, publishes `chat_reordered`, and
  `api.reorderChat` exists on the client — all covered by tests.