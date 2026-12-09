# Progress — Goal 05: Board UI

## Iteration 1 (2026-12-09)

### Done

- **Read the master plan** (`investigations/kanban-scheduler-plan.md`) and
  surveyed the existing code: `chat.js` (replay/dedupe + collapsible bubble
  pattern), `events.js` (SSE stream), `api.js`, `nav.js`, `main.js`, the
  partials/CSS conventions, the test harness, and the goal-04 server API
  (`/api/board*`, `/api/scheduler/*`, board + `card-<id>` SSE channels).
- **`static/js/board.js`** (new): `createBoardModule` with
  - five-column Kanban rendering (backlog/todo/wip/done/failed), cards show
    title + truncated description, ordered by position;
  - HTML5 drag-and-drop between columns (backlog/todo draggable;
    wip/done/failed read-only), moves via `POST /api/board/cards/<id>/move`;
    server reconciles via SSE `board` events;
  - backlog card editing (title/description/goal via `PUT`), new-card form
    (`POST /api/board/cards`), delete with the existing confirm dialogue;
  - scheduler start/stop buttons + status line; per-wip-card Stop button
    (`POST /api/board/cards/<id>/stop`);
  - card detail panel: Events tab replays `GET .../events?after_seq=N` and
    appends live `card_event` SSE rows deduped by seq; per-kind styling
    (model message, collapsible tool-call/result bubbles, duplicate
    warning/blocked, progress notes, complete/blocked/error), thinking
    indicator; History tab renders `GET .../history` rows (from → to,
    reason, exit status, error, timestamps, oldest at top).
- **`static/js/api.js`**: added board/scheduler client methods (listBoard,
  getCard, createCard, updateCard, deleteCard, moveCard, stopCard,
  cardEvents, cardHistory, boardHistory, schedulerStatus, startScheduler,
  stopScheduler).
- **`static/js/events.js`**: added `BOARD_EVENTS` list and
  `attachChannel(channel)` so the stream can subscribe to `board` /
  `card-<id>` channels (one channel at a time; board.js attaches
  `card-<id>` while a card is selected, `board` otherwise).
- **Markup**: new `partials/view-board.html` (board view section with all
  element ids board.js expects), nav entry in `partials/nav.html`, script
  tag in `partials/foot.html`, stylesheet link in `partials/head.html`,
  partial marker in `index.html`.
- **`static/css/board.css`** (new): columns, cards, detail panel, tabs,
  per-kind event styling, history rows.

## Iteration 2 (2026-12-09)

### Done

- **`nav.js`**: added `"board"` to `VIEWS` (between chat and feeder).
- **`main.js`**: added all board element ids to the `el` map (including the
  `boardColumns` per-column map), added `board-view` to `el.views`,
  instantiated `createBoardModule(deps)`, wired it, refresh it on boot and
  on `onShow("board")` (board + scheduler status), and poll scheduler
  status every 5 s while the board view is active.
- **`board.js`**: `move()` now sends an explicit end-of-column position
  (deterministic drop order); exported `refreshScheduler` (used by main.js).
- **`tests/load.js`**: loads `board.js` and exports `createBoardModule`.
- **`tests/board.test.js`** (new, ~25 tests): column rendering + position
  order + truncated description, draggability rules, wip Stop / backlog
  Delete buttons, drag-drop move call (body `{column, position}`), no-op
  same-column drop, failed-move error message, backlog edit form open/save
  (+ empty-title client-side error), create card, delete with confirm
  (ok + cancel), scheduler start/stop button states and API calls, wip
  card stop, event replay rendering, per-kind styling, collapsible tool
  bubbles, SSE append + seq dedupe, channel attach (board vs card-<id>),
  thinking indicator, board SSE reconcile refresh, history tab rendering
  (transitions/reasons/timestamps, exit status + error, empty placeholder).
- **Test fallout fixed**: `css.test.js` (6 views, 5 btn-clusters),
  `nav.test.js` + `settings.test.js` (added `board` to their views maps),
  `main.test.js` (board/scheduler fetch routes, FakeEventSource stub for
  boot, el-wiring cross-check extended to board.js with a statement-anchored
  regex so local `el.type`/`el.className` vars are not flagged).

## Iteration 3 (2026-12-09)

### Done

- **Ran `board.test.js` for the first time**: 16 passed / 14 failed. Diagnosed
  each failure against the real server code (`server.py`, `board.py`) and the
  harness (`harness.js`).
- **`board.js` fixes**:
  - `onDrop`: same-column no-op now also requires `drag.from === column`, so a
    card that moved columns mid-drag is still sent to the server (which
    refuses wip moves with 409 — the failed-move test scenario).
  - `buildEventNode` restructured: every non-collapsible event now goes
    through a new `buildEventWrapper(event, style)` helper that adds both the
    raw-kind class (`board-event-<kind>`) and a severity class
    (`board-event-warning/error/ok/note/model_message`); `buildCollapsible`
    now prepends the same `board-event-label` (iter/step) line so tool
    bubbles have a stable first child (tests index `children[0]`/`[1]`).
  - `startScheduler`/`stopScheduler`: optimistically update
    `state.scheduler.running` + `renderScheduler()` after a successful call
    (the SSE `scheduler_status` board event reconciles; the local update is
    the fallback when the channel isn't attached).
  - `wireStream` board handler: `scheduler_status` payloads now update
    `state.scheduler` and re-render the controls.
  - `renderEditForm`: the goal textarea now round-trips the raw goal text
    (`goal.title + "\n" + goal.body`), matching what the server stores and
    what `PUT` expects — previously it sent the card title as the goal body.
- **`board.test.js` fixes** (tests were wrong, not the module, in these cases):
  - "position order" test: pass the ordered fixture directly to `setup()`
    instead of reinstalling fetch mid-test.
  - "truncated description": harness `expect` has no `toBeLessThanOrEqual`.
  - "saving the edit form": expected `goal` is now the round-tripped raw
    goal text.
  - "failed move": `dragging.from` set to `"todo"`.
  - "start button": call `board.refreshScheduler()` first.
  - "board SSE reconcile": emit the real payload shape
    `{ type: "card_moved", data: {...} }` on the `board` channel.
  - Six tests that opened card `w1` got explicit routes including
    `GET /api/board/cards/w1`.

## Iteration 4 (2026-12-09)

### Done

- **Ran `board.test.js`**: 27 passed / 3 failed. Fixed all three:
  - *failed move*: ordering — refresh first, then set the error message.
  - *collapsed bubbles*: test indices fixed for the prepended label line.
  - *history tab*: harness `expect` has no `toMatch`; regex + truthy.
- **Verified**: `node ralphman/tests/board.test.js` → **30 passed, 0
  failed**. Deleted the temporary `ralphman/tests/_dbg.js` debug script.
- **Full suite**: `node ralphman/tests/run-all.js` → **11/11 test files
  passed**.

## Iteration 5 (2026-12-09) — FINAL

### Done

- **Re-verified the full suite**: `node ralphman/tests/run-all.js` →
  **11/11 test files passed** (board.test.js included, 30/30).
- **Manual smoke test** (throwaway server on port 8765 with
  `--data-dir /tmp/smoke-data`, driven via the API — the same endpoints
  the board UI consumes):
  1. `POST /api/board/cards` → card created in backlog ✓
  2. `POST .../move {column: "todo"}` → card in to-do ✓
  3. `POST /api/scheduler/start` → scheduler picked the card up
     (`GET /api/scheduler/status` showed `running: true,
     currentCardId: <card>`) ✓
  4. Polled `GET .../events?after_seq=0` → events streamed live
     (`iteration_start`, `system_prompt`, `error`) ✓
  5. Card landed in **failed** with `exit_status: "failed"` ✓
  6. `GET .../history` → full transition chain recorded:
     `null→backlog (create)`, `backlog→todo (user)`, `todo→wip
     (scheduler)`, `wip→failed (scheduler, exit_status=failed, error=…)` ✓
  7. `GET /api/board/history` → board-wide feed works ✓
  8. Cleanup: scheduler stopped, card deleted, server killed, temp data
     removed ✓
- **Note on the run outcome**: the card failed with
  `TypeError: _default_chat() missing 1 required positional argument:
  'settings'` — a **pre-existing bug in `ralph2/engine.py`** (line 323
  calls `chat(messages)` but `_default_chat` at line 89 requires
  `(messages, settings)`). This is outside Goal 05's scope (the goal's
  acceptance criterion is "lands in done **or failed** with events visible
  live", which is satisfied), and `ralph2/` is not part of this goal's
  deliverables. Flagged for a future goal/fix.
- **Committed** all changes.

### Definition of done

- [x] `node ralphman/tests/run-all.js` passes (11/11 files, new + existing).
- [x] Manual smoke test: create card → move to to-do → start scheduler →
      events streamed live → card landed in failed (terminal column) with
      full history recorded.
- [x] `ralph/`, `ralph_feeder.py`, `goals/` untouched (only `goals/05-board-ui.md`
      deletion, which was pre-existing in the workspace before this goal's work).
- [x] `PROGRESS.md` updated.