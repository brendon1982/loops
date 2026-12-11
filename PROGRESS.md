# Goal 40 progress

## Done

- **Iterations endpoint**: `GET /api/board/cards/<id>/iterations` —
  `card_iterations()` + `_read_goal_iterations()` in `ralphman/board_api.py`
  read the goal DB's `iterations` table (`number, status, started,
  finished, steps, tokens`) oldest first. `tokens` returned as-is
  (currently always NULL; engine untouched per scope).
- **Progress folded into card detail**: `get_board_card` now also returns
  `progress: {text, updated}` via new `_read_goal_progress()` (empty text
  / `None` timestamp when no record exists).
- **Tags endpoint**: `GET /api/board/cards/<id>/tags` via
  `board.BoardStore.tags_for_card`.
- **Links endpoint**: `GET /api/board/cards/<id>/links` via
  `links_for_card`; each entry gains a `card` field resolving the other
  card to `{id, title, column}`, degrading to the bare id string when the
  target card no longer exists.
- **Comments endpoint**: `GET /api/board/cards/<id>/comments` via
  `comments_for_card`.
- **Routing**: new subpaths handled in `handle_board_get` in
  `board_api.py` (server.py already routes all `/api/board/cards/...`
  GETs there); same 404/400 conventions (`validate_card_id`,
  `CardNotFoundError` -> 404).
- **Tests**: 13 new tests in `ralphman/tests/test_board_api.py`
  (happy path + empty + 404 per endpoint, progress in card detail,
  links-degrade case). Note: `delete_card` cascades link rows away, so
  the degrade test removes the target card row directly to simulate an
  orphaned link row (which `links_for_card` documents as possible).

## Verification

- `python -m unittest ralphman.tests.test_board_api` — 50 tests OK.
- `python -m unittest ralphman.tests.test_board ralphman.tests.test_features_api
  ralphman.tests.test_pipeline_api ralphman.tests.test_board_sse` —
  217 tests OK.

Goal complete.