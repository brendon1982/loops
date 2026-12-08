# Goal 04: Board API endpoints + SSE channels — DONE

## Iteration 1 (planning + design)

Inspected the workspace: goals 01–03 are committed (board store, ralph2
engine, scheduler). `server.py` already has the scheduler helper functions
(`scheduler_status/start/stop/stop_current`, `get_scheduler`) but NO HTTP
routes for board/scheduler yet.

Design decisions for this iteration:

1. **Routing**: add board/scheduler routes to `do_GET`/`do_POST`/`do_PUT`/
   `do_DELETE` in `RalphManHandler`, following the existing prefix-matching
   style. Card ids are uuid4 hex; validate with a strict regex → 404 on
   mismatch (unknown id).
2. **Goal text**: the goal DB `goal` table (title/body/prompt, id=1) is
   written by the API layer (create/update card) and read by the events
   endpoint. Board store stays untouched (history rows are store-written;
   endpoints only read them).
3. **SSE channels**: reuse the existing bus with channel names `board` and
   `card-<id>`. Extend `_serve_sse` to accept `?channel=` (validated:
   `board` or `card-<hex>`); keep `?chatId=` working unchanged.
4. **card-<id> event publishing**: **poll-and-publish from the server**
   (chosen over engine-side publishing because `ralph2` must stay
   dependency-free of the server and the engine writes events from worker
   threads). A daemon thread started lazily on first `card-<id>`
   subscription polls each watched goal DB for new event rows and publishes
   them on the bus. Documented in code.
5. **Validation rules**:
   - PUT (edit) only for `backlog` cards → 409 otherwise.
   - DELETE refuses `wip` cards → 409.
   - move: `wip` cards cannot be moved manually → 409; invalid column → 400;
     unknown card → 404.
   - stop: wip-only, requires scheduler running with that card → 409.
6. **Tests**: new `ralphman/tests/test_board_api.py` using the
   `test_chat_endpoints.py` pattern (real ThreadingHTTPServer on an
   ephemeral port, `server.configure(data_dir=tmpdir)` so the real `data/`
   folder is never touched).

## Iteration 2 (verification of existing implementation)

Inspected the uncommitted working tree: the full board/scheduler API
implementation from iteration 1 is already present in `server.py`
(routes in `do_GET`/`do_POST`/`do_PUT`/`do_DELETE`, board helper
functions, goal-text helpers, card-event poller) and `events.py` has the
new `EventBus.channels()` method. Verified by reading the code that all
13 endpoints from the goal table are wired, the validation rules match
the design (404 unknown id, 400 invalid column, 409 wip-move/edit/delete
refusals), and the poll-and-publish design is documented in code.

Ran the existing Python test suites to check for regressions:

- `python -m unittest ralphman.tests.test_board ralphman.tests.test_scheduler
  ralphman.tests.test_sse ralphman.tests.test_server` → 82 tests OK.
- `python -m unittest ralphman.tests.test_board_migrations
  ralphman.tests.test_chat_endpoints ralphman.tests.test_chat_engine
  ralphman.tests.test_chats ralphman.tests.test_events
  ralphman.tests.test_migrations ralphman.tests.test_settings
  ralphman.tests.test_turns` → 171 tests OK.

No regressions from the uncommitted changes. `ralph/`, `ralph_feeder.py`,
and other goal files are untouched (git status shows only GOAL.md,
PROGRESS.md, the deleted `goals/04-board-api-sse.md`, `events.py`, and
`server.py` modified).

Note: `goals/04-board-api-sse.md` shows as deleted in git status — this
appears to be the feeder removing the goal file after claiming it; leave
it as-is.

## Iteration 3 (deep code review; test-writing prep)

Re-read the full implementation in `server.py` (board helpers, goal-text
helpers, card-event poller, all routes in `do_GET`/`do_POST`/`do_PUT`/
`do_DELETE`, `_serve_sse` channel handling, `_validate_sse_channel`),
`events.py` (`channels()`), `board.py` (store API: `create_card`,
`move_card`, `reorder`, `card_history`, `board_history`, history survives
deletion), `board_migrations.py` (goal DB `events` table columns:
seq/iteration/kind/step/payload/created), and `scheduler.py` (Scheduler
API: `start/stop/stop_current/is_running/current_card_id`, `LoopResult`
shape from `ralph2/engine.py`: status/error/iterations/final).

Confirmed the implementation matches the design and the goal table; no
code changes were needed this iteration. Also confirmed the test
patterns to copy: `test_chat_endpoints.py` (real ThreadingHTTPServer on
an ephemeral port, `server.configure(root=tmpdir, data_dir=tmpdir/data)`,
restore module attrs in tearDown) and `test_sse.py` (FakeHandler/FakeWFile
driving `_serve_sse` directly, `server.sse_shutdown` event, bus
`subscriber_count` waits).

Key facts for the tests:
- `configure()` rebuilds `board_store` and stops/replaces `scheduler`, so
  each test gets a fresh board DB in the temp dir.
- Card ids are 32-char hex; `validate_card_id` rejects anything else
  (404). Invalid column on move → 400; wip move/edit/delete → 409;
  edit non-backlog → 409; stop non-wip or scheduler-not-running → 409.
- `move` with same column + position calls `store.reorder` (no history
  row); cross-column move writes a history row with reason `user`.
- Goal text: first line of `goal` body → goal.title, rest → goal.body.
- Card events endpoint: `?after_seq=N&limit=N`, returns
  `{cardId, afterSeq, lastSeq, events}` oldest first.
- Board history: `?limit=&offset=`, newest first; per-card history
  oldest first and survives card deletion.
- Scheduler start/stop publish `scheduler_status` on the `board` channel;
  card create/move/delete publish `card_created`/`card_moved`/
  `card_deleted`/`card_updated`.
- For loop-outcome history tests, replace `server.scheduler` with a
  `Scheduler(store, fake_runner)` using a fake runner returning
  `LoopResult("complete")` (dataclass in `ralph2/engine.py`), or move
  cards via the store directly.

## Iteration 4 (API contract confirmed)

Re-read the implementation end-to-end to pin down the exact HTTP contract
for the tests (no code changes this iteration):

- `GET /api/board` → `{"columns": {backlog, todo, wip, done, failed}}`.
- `POST /api/board/cards` → 201 card dict; empty title → 400; non-string
  title/description/goal → 400. Goal text split: first line → goal.title,
  rest → goal.body (verified `_write_goal_text`).
- `GET /api/board/cards/<id>` → card + `goal` {title, body, prompt};
  bad id → 404 (regex `^[0-9a-f]{32}$`); unknown id → 404.
- `PUT` edit: non-backlog → 409 (message contains "backlog"); unknown → 404.
- `DELETE`: wip → 409; unknown → 404; history rows survive deletion
  (store keeps `card_history`; verified in `board.py`).
- `POST .../move`: wip → 409 (message contains "wip"); invalid column → 400
  (store `_validate_column`); same-column+position → `store.reorder` (no
  history row); cross-column → history row reason `user`.
- `POST .../stop`: non-wip / scheduler not running / wrong card → 409 with
  `{ok: false}`; success → 200 `{ok: true}`.
- `GET .../events?after_seq=&limit=` → `{cardId, afterSeq, lastSeq, events}`
  oldest first; events table columns seq/iteration/kind/step/payload/created
  (payload JSON-decoded).
- `GET .../history` → `{history: [...]}` oldest first; `GET /api/board/history`
  → `{history: [...]}` newest first, `?limit=&offset=`, non-int → 400.
- Scheduler: `GET /api/scheduler/status` → `{running, currentCardId}`;
  `POST /api/scheduler/start` → 200/409; `DELETE /api/scheduler/stop` →
  200/409. `scheduler_start/stop` publish `scheduler_status` on `board`.
- SSE: `?channel=board` always valid; `?channel=card-<id>` requires the card
  to exist (404 otherwise); other names → 400; both chatId+channel or
  neither → 400. Card poller starts lazily on first `card-<id>` subscribe,
  high-water mark = current max seq at subscribe time (so tests must write
  goal-DB event rows AFTER subscribing), poll interval 0.5 s
  (`server.CARD_POLL_INTERVAL`).
- Test isolation notes: `configure()` stops the old scheduler and resets
  `server.scheduler = None`; `shutdown_all()` calls `_stop_card_poller()`
  (sets the stop event) — SSE tests must `server._card_poll_stop.clear()`
  before subscribing so a later `shutdown_all()` cannot leave the flag set
  for the next test. `LoopResult(status, error="", iterations=0, final="")`
  dataclass in `ralph2/engine.py`; fake runner signature
  `loop_runner(card, cancel_event) -> result`.

## Iteration 5 (tests written; two implementation bugs fixed)

Wrote the two new test files and fixed two real bugs the tests exposed:

### New tests

- **`ralphman/tests/test_board_api.py`** (36 tests): every endpoint's happy
  path plus validation rules, using the `test_chat_endpoints.py` pattern
  (real ThreadingHTTPServer on an ephemeral port, `server.configure(root=
  tmpdir, data_dir=tmpdir/data)`, module attrs restored in tearDown):
  - board snapshot (empty + grouped/ordered by position);
  - create card (201, goal DB file exists, create history row; empty title
    → 400; non-string fields → 400);
  - get card (metadata + goal text; unknown/malformed id → 404; unknown
    subpath → 404);
  - update card (backlog only; non-backlog → 409; unknown → 404;
    non-string → 400);
  - delete card (removes card + goal DB; wip → 409; unknown → 404);
  - move (cross-column writes `user` history row; same-column+position
    reorders WITHOUT a history row; wip → 409; invalid column → 400;
    unknown → 404; non-string column → 400);
  - stop (non-wip → 409; no scheduler → 409; running loop → 200 via a fake
    `Scheduler(store, fake_runner)` with the card in `todo`; wrong card →
    409; unknown → 404);
  - card events paging (`?limit=`/`?after_seq=`, payload JSON-decoded,
    negative params → 400, unknown card → 404);
  - history: per-card oldest-first, survives deletion; board-wide
    newest-first with `?limit=&offset=` paging; bad params → 400;
    loop-outcome history (scheduler moves backlog→todo→wip→done with
    reasons create/user/scheduler/scheduler and exit_status complete);
  - scheduler status/start/stop (200/409 transitions).
- **`ralphman/tests/test_board_sse.py`** (9 tests): FakeHandler/FakeWFile
  driving `_serve_sse` directly (test_sse.py pattern):
  - validation: `board` valid; invalid name → 400; unknown card channel →
    404; chatId+channel together → 400; neither → 400;
  - `board` channel receives `card_created`/`card_moved`/`card_deleted`
    and `scheduler_status` publishes;
  - `card-<id>` channel receives polled goal-DB event rows written AFTER
    subscribing (high-water mark semantics), and ignores rows written
    before subscribing.

### Implementation fixes found by the tests

1. **`server.py` move route status mapping**: the 409-vs-400 check used
   `"wip" in message`, but the store's invalid-column message lists all
   columns ("allowed: backlog, todo, wip, ..."), so an invalid column was
   wrongly reported as 409. Changed to `message.startswith("A wip card")`
   (the wip-refusal message), so invalid column → 400 and wip move → 409.
2. **`server.py` `update_board_card` goal title**: when editing a card,
   the goal row's title is now written from the card's (possibly just
   edited) title, with the goal text supplying the body — previously the
   goal title stayed stale after a title edit.

### Test-isolation lessons

- `sse_shutdown` is module-global and `shutdown_all()` sets it; the SSE
  test setUp must `server.sse_shutdown.clear()` (and clear
  `_card_poll_stop` / `_card_watch`) or handlers exit immediately.
- FakeHandler must delegate `_validate_sse_channel` to the real handler
  method (bound via `server.RalphManHandler._validate_sse_channel(self,
  channel)`).
- The scheduler's default poll interval is 1.0 s; stop tests must put the
  card in `todo` first and wait for the fake runner to start (up to 10 s).

### Verification

- `python -m unittest ralphman.tests.test_board_api ralphman.tests.test_board_sse`
  → 45 tests OK.
- Full Python suite: `test_board test_scheduler test_sse test_server
  test_board_api test_board_sse` → 127 tests OK; `test_board_migrations
  test_chat_endpoints test_chat_engine test_chats test_events
  test_migrations test_settings test_turns` → 171 tests OK. No regressions.
- `ralph/`, `ralph_feeder.py`, and other goal files untouched (git status:
  only GOAL.md, PROGRESS.md, the feeder-deleted `goals/04-board-api-sse.md`,
  `events.py`, `server.py` modified, and the two new test files).

## Definition of done

- [x] New API tests pass; existing suites still pass (no regressions).
- [x] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [x] Update `PROGRESS.md`.
