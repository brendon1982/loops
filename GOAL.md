# Goal 04: Board API endpoints + SSE channels

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01–03 are done (storage, `ralph2` engine, scheduler). This goal is
Phase 4: the HTTP API and live events.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- Follow the existing `server.py` routing style and the `events.py` SSE
  bus patterns. Dependency-free: stdlib only.
- History rows are written by the board store (goal 01), not by the API
  layer — endpoints only read them.
- Tests must not touch the real `data/` folder.

## What to build

### 1. Board endpoints in `ralphman/server.py`

| Method | Path | Purpose |
|--------|------|---------|
| GET | /api/board | All cards grouped by column, ordered by position |
| POST | /api/board/cards | Create a card in backlog (title, description, goal text) |
| GET | /api/board/cards/<id> | Card metadata + goal text |
| PUT | /api/board/cards/<id> | Edit card (backlog cards only: title, description, goal text) |
| DELETE | /api/board/cards/<id> | Delete card and its goal DB (refuse if in wip) |
| POST | /api/board/cards/<id>/move | Change column and/or position (body: column, position) |
| POST | /api/board/cards/<id>/stop | Stop the running loop for this card (wip only) |
| GET | /api/board/cards/<id>/events | Paged event stream from the goal DB (?after_seq=N) |
| GET | /api/board/cards/<id>/history | Full movement history for a card (oldest first) |
| GET | /api/board/history | Board-wide movement history (newest first, ?limit=&offset=) |
| GET | /api/scheduler/status | Scheduler running? current card id? |
| POST | /api/scheduler/start | Start the scheduler |
| DELETE | /api/scheduler/stop | Stop the scheduler |

Validation rules:
- Only `backlog` cards are editable; moving a card out of backlog is
  allowed; moving a `wip` card manually is refused (only the scheduler
  moves cards in/out of wip).
- Unknown card ids → 404; invalid column → 400.

### 2. SSE channels

Extend the event bus usage with board-scoped channels:
- `board` channel: published on every card create/move/delete and scheduler
  status change.
- `card-<id>` channel: published on every new event row for that card's
  goal DB (the engine/scheduler publish after writing; or poll-and-publish
  from the server — pick one and document it).
- Clients subscribe via the existing `GET /api/events` mechanism.

### 3. Tests

- `ralphman/tests/test_board_api.py` (or extend `test_server.py` patterns):
  every endpoint's happy path plus the validation rules above.
- History endpoints: per-card history oldest-first; board-wide history
  newest-first with paging; history rows present after create, moves, and
  loop outcomes; history survives card deletion.

## Definition of done

- [ ] New API tests pass; existing suites still pass (no regressions).
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.
