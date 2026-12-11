# Progress

## Goal 41: Board API — write endpoints for tags and comments — DONE

Implemented and verified:

1. **Tags** — `POST /api/board/cards/<id>/tags` with body
   `{"add": [...], "remove": [...]}` (either or both; at least one
   required → 400). Delegates to the store's `add_tags` / `remove_tags`
   (normalisation stays in the store). Returns
   `{"cardId": ..., "tags": [...]}` with the full tag list after the
   operation.
2. **Comments** — `POST /api/board/cards/<id>/comments` with body
   `{"text": "...", "author": "..."}`. `text` required, non-empty after
   trim (400 otherwise); `author` defaults to `"user"`. Returns the
   created comment row (201). Append-only: no update/delete endpoints.
3. **Events** — `_publish_board("card_tags_updated", {"cardId", "tags"})`
   and `_publish_board("card_comment_added", {"cardId", "comment"})`
   after each successful write, following the existing convention.
4. **Routing** — new paths handled in `board_api.handle_board_post`
   (server.py already routes `/api/board/cards/*` POSTs there); 404 for
   unknown cards, 400 for bad payloads, per existing conventions.
5. **Tests** — 13 new tests in `ralphman/tests/test_board_api.py`:
   add/remove/combined tags, normalisation, missing add/remove → 400,
   bad payload → 400, unknown card → 404, board-event published for
   both operations, comment happy path (visible via the Goal 40 GET
   endpoint), default author, empty-text rejection, unknown card → 404.

Verification: `python -m unittest ralphman.tests.test_board_api` (62
tests OK), related suites (test_board, test_board_sse, test_features_api,
test_server, test_module_split, test_events_log — 261 tests OK), and the
full `python run_tests.py` (12/12 files passed).

Note: the durable events_log payload does not carry a `type` field (the
bus wraps with the type, the log row stores the raw payload), so the
event tests filter on `cardId` + the state key instead.