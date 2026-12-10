# Goal 11: Features API and chat tools

Expose features over REST + SSE and give the chat bot the tools to
create, read, update, and decompose features. After this goal the
chat bot is the only creator of features and goals (manual UI
creation is removed in goal 15).

Depends on: goal 10 (features schema and store).

## Context — the existing patterns to copy

- `ralphman/board_api.py`: card endpoints (`/api/board/cards...`),
  goal text split into title/body, validation, SSE emission on
  changes. Feature endpoints mirror these.
- `ralphman/server.py`: thin router — add `/api/board/features...`
  routes.
- `ralphman/events.py` / SSE: board channels (`board`, `card-<id>`);
  add feature-scoped events (`feature_moved`, `feature_updated`)
  following the existing card event shape.
- `tools/board_tools.py` + `tools/core.py`: the three registration
  points (spec list, dispatch branch, metadata label). Board tools
  are chat-registry only — keep it that way.
- `tools/board_support.py`: board path resolution.

## What to build

1. **REST endpoints** (mirror the card endpoints):
   - `GET /api/board/features` — all features with status, position,
     needs_attention, and their cards (ids + titles + columns).
   - `POST /api/board/features` — create (title, description).
   - `GET/PUT/DELETE /api/board/features/<id>` — read / edit
     (title, description, status where allowed) / delete.
   - `POST /api/board/features/<id>/move` — status/position change
     (user-driven moves). **Settled policy:** a feature may be moved
     between any columns except out of `wip` while one of its goal
     loops is in flight; the user stops the feature first (stop
     button, see below), then may move it.
   - `POST /api/board/features/<id>/stop` — stop the feature's
     currently running goal loop (same mechanism as the per-card
     stop: the scheduler's cancel event, scoped to the feature's wip
     card). After the stop lands (goal card leaves `wip`, feature
     gets its attention flag), the feature becomes movable.
   - `GET /api/board/features/<id>/history`.
   - Card creation accepts an optional `feature_id` (validated: the
     feature must exist).

2. **SSE**: emit feature events on create/update/move/delete so the
   board view re-renders live (same pattern as `card_moved`).

3. **Chat tools** (chat registry only, three registration points
   each):
   - `feature_create(title, description)` — creates a feature in
     `backlog` (or `todo` if the bot is told to start work).
   - `feature_list(status?, limit?)`.
   - `feature_read(feature_id)` — feature record + its goals (titles,
     columns, statuses) + recent history.
   - `feature_update(feature_id, title?, description?, status?)`.
   - `feature_delete(feature_id)`.
   - `board_create` gains an optional `feature_id` parameter so the
     bot decomposes a feature into goal cards in the same call.
   - `board_search`/`board_query` already cover feature search once
     goal 10 indexed feature text — no changes needed, but add a
     note to the tool descriptions that features are searchable.

4. **Tests**:
   - Python: endpoint tests (extend `test_board_api.py` style), SSE
     event tests, chat tool dispatch tests (extend
     `tools/test_board_tools.py` style), `feature_id` validation on
     card creation.
   - JS: extend the board/chat test harness only if endpoints are
     consumed by existing views (goal 15 does the UI); otherwise
     skip.

## Acceptance criteria

- [ ] Feature CRUD + move + history endpoints work with validation
      and SSE events.
- [ ] Chat bot can create features, list/read/update them, and
      create goal cards attached to a feature.
- [ ] Loops still have no board access (registry unchanged).
- [ ] The full Python test suite passes.
