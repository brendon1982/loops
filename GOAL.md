# Goal 05: Board UI (Kanban view + chat-style card detail)

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01–04 are done (storage, engine, scheduler, API/SSE). This goal is
Phase 5: the frontend.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- Dependency-free frontend: plain HTML/CSS/JS matching the existing
  `ralphman/static/` conventions — module pattern like `chat.js`, shared
  `api.js` client, styles in `static/css/`, nav entry in `nav.js`.
- JS behavior tests use the existing harness (`ralphman/tests/harness.js`,
  run with `node ralphman/tests/run-all.js`).
- The Board view is powered exclusively by the SQLite-backed API
  (`/api/board`, `/api/board/cards/<id>/events`, `/api/scheduler/*`) and
  SSE — never by filesystem data.

## What to build

### 1. Board view (`static/js/board.js`, markup in `index.html`, nav entry)

- Five columns: backlog, to-do, wip, done, failed.
- Cards show title (and truncated description); ordered by position.
- Drag-and-drop between columns; reorder within to-do. Moves call
  `POST /api/board/cards/<id>/move`. The server is authoritative —
  reconcile on SSE `board` events.
- Backlog cards: click to edit (title, description, goal text) via
  `PUT /api/board/cards/<id>`. New card button posts to
  `POST /api/board/cards`. Delete via the delete endpoint (with the
  existing confirm dialog).
- Wip/done/failed cards are read-only.
- Scheduler controls: start/stop buttons wired to
  `POST /api/scheduler/start` / `DELETE /api/scheduler/stop`, with status
  from `GET /api/scheduler/status`.
- Stop button on the wip card wired to
  `POST /api/board/cards/<id>/stop`.

### 2. Card detail panel (chat-style)

- Opens when a card is selected; renders the goal's events from
  `GET /api/board/cards/<id>/events?after_seq=N` and appends live via the
  `card-<id>` SSE channel, deduped by `seq` — the same replay/dedupe
  pattern as `chat.js`.
- Visual language borrowed from the chat: collapsible tool-call bubbles,
  thinking indicator while the loop runs, distinct styling per event kind
  (model message, tool call, tool result, duplicate warning, progress
  note, completion/blocked/error).
- Reuse or extract shared rendering helpers from `chat.js` where sensible;
  do not fork the chat code into an unmaintainable copy.
- **History section**: in the card detail panel, a History tab/section
  showing the card's full movement history from
  `GET /api/board/cards/<id>/history` — column transitions (from → to),
  reason (create/user/scheduler/recovery/stop), exit status and error when
  present, with timestamps. Newest at the bottom, chat-style. Optionally a
  board-wide activity feed from `GET /api/board/history`.

### 3. Tests

- JS behavior tests for the board module via the harness: rendering
  columns, drag-drop move calls, backlog editing, scheduler controls,
  card detail event rendering and SSE append/dedupe, and the history
  section rendering (transitions, reasons, timestamps).

## Definition of done

- [ ] `node ralphman/tests/run-all.js` passes (new + existing tests).
- [ ] Manual smoke test: create a card in backlog, move it to to-do, start
      the scheduler, watch it run live in the card detail panel, see it
      land in done or failed.
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.
