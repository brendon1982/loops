# Goal 41: Board API — write endpoints for tags and comments

Goal 40 adds the read endpoints for tags and comments; this goal adds
the write side so the goal dialog's Goal tab can offer inline tag
editing and an add-comment box. Links stay read-only in the API: link
creation remains with the chat-bot tools (`tools/goal_link.py`),
consistent with the board's "manual creation is gone from the UI"
policy.

The store methods already exist in `ralphman/board.py`
(`add_tags`, `remove_tags`, and the comment insert used by
`comments_for_card` / `tools/goal_comment.py`); what is missing is the
HTTP layer and the board-event publishes so open dialogs refresh.

## Scope

1. **Tags**: `POST /api/board/cards/<id>/tags` with body
   `{"add": ["a", "b"], "remove": ["c"]}` (either or both keys; at
   least one required -> 400 otherwise). Delegate to the store's
   `add_tags` / `remove_tags` (tag names are normalised — trimmed,
   lowercased — by the store; keep that behaviour). Return the
   card's full tag list after the operation.
2. **Comments**: `POST /api/board/cards/<id>/comments` with body
   `{"text": "...", "author": "..."}`. `text` is required and must be
   non-empty after trimming (400 otherwise); `author` defaults to
   `"user"` for UI-originated comments (the chat bot tools keep their
   own default). Comments are append-only: no update/delete endpoints.
   Return the created comment row.
3. **Events**: publish on the board channel after each successful
   write (`card_tags_updated` / `card_comment_added` payloads carrying
   the card id and the new state), following the existing
   `_publish_board` convention in `ralphman/board_api.py`, so the board
   view's refresh-on-event logic picks the change up.
4. Route the new paths in `ralphman/server.py` with the existing
   404/400 conventions.
5. Tests: add/remove tags (including normalisation), comment creation
   (default author, empty-text rejection), 404 for unknown cards, and
   that the board event is published.

## Explicitly out of scope

- Link creation/deletion endpoints (chat-bot tools remain the only
  creator).
- Comment edit/delete (append-only by design).
- Any UI changes (Goal 42).

## Acceptance criteria

- Tags can be added and removed via the API and the response reflects
  the full tag list; comments can be added and appear in the Goal 40
  comments endpoint.
- Board events are published for both operations.
- All new tests pass; existing tests still pass.