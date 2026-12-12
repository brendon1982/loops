# Goal 19 — Progress

## Iteration 1 — inspection + decisions (DONE)

Read: `turns.py`, `watch_dispatcher/{core,delivery,evaluation,_common}.py`,
`chat_api.py`, `chat_api_routes.py`, `chats/store.py` (no watch code —
confirmed), `migrations/board_schema_migrations.py` (migration 13 creates
`watch_subscriptions` with CHECK `pending|fired|expired`; latest board
version is 14), `tools/watch_support.py` (STATUS_* constants),
`static/js/chat.js`, `chat-stream.js`, `api.js`, `partials/view-chat.html`,
and the relevant tests (`test_watch_dispatcher.py`, `watch_dispatcher_helpers.py`,
`test_chat_endpoints_*`, `test_board_migrations_upgrade*`,
`test_board_migrations_goal_registration.py`, `test_turns.py`).

### Decisions (recorded per GOAL.md scope items 2 and 5)

1. **Stop-flag storage: durable, in the chat catalogue DB.** New
   `chat_stop_flags` table (chat_id PK, created REAL) in the chats
   catalogue schema (new migration in `chat_migrations.py`; latest chats
   version is 3). `TurnManager` gains `set_stop(chat_id)` /
   `clear_stop(chat_id)` / `is_stop_set(chat_id)` backed by an injectable
   store seam (default = `paths.get_chat_store()`); the dispatcher reads
   the same flag through the turn manager. In-memory was rejected: the
   goal requires durability across restarts.
2. **Fired subscriptions while the stop flag is set: left `fired`
   (refined in iteration 2).** The fire already happened; cancelling
   would lose the notification. The dispatcher checks the flag in
   `_deliver` (before enqueue/start), `_drain` (before each queued
   item) and `_deliver_fired` (replay skips stopped chats); a
   suppressed subscription stays `fired` and the sweep's replay
   re-delivers it once the user clears the flag — no state is lost.
   Pending subscriptions of a stopped chat are not evaluated by the
   sweep (they stay pending, re-evaluated after the flag clears).
3. **UI state: fields on the chat record.** `get_chat` already carries
   `watchPending` / `turnRunning`; add `stopFlagged` (chat-level stop
   flag) to the same payload. No dedicated endpoint. The UI shows the
   Stop button when `turnRunning || watchPending || stopFlagged` and a
   "Cancel watch" button while `watchPending`.
4. **Cancel-watch pending detection: dangling watch call in history**
   (same predicate as `watchPending`), not subscription rows — the
   escape hatch must work even for orphans whose rows were lost.
   Cancelling marks the chat's pending subscription rows `cancelled`
   (best-effort) and appends the synthetic tool result against the
   dangling call_id.
5. **Migration 15 (board): rebuild `watch_subscriptions`** with the
   CHECK extended to `('pending','fired','expired','cancelled')` via
   `helpers.rebuild_table` (CHECK constraints cannot be altered in
   place; existing rows copy untouched; indexes recreated).
6. **Sweep backstop**: in `sweep()`, cancel pending subscriptions whose
   chat no longer exists — best-effort `chat_store.get_chat`; a broken
   read must NOT cancel (only a confirmed ChatNotFoundError cancels).
7. **`delete_chat`**: cancel the chat's pending subscriptions first
   (board store `cancel_pending_for_chat(chat_id)`), then delete the
   chat row; also clear the stop flag. Orchestration in
   `chat_api.delete_chat` (chat store cannot reach the board DB).
8. **`stop_chat_turn`**: sets the current turn's cancel flag AND the
   chat-level stop flag; returns True when the chat is stoppable
   (turn running, or pending watch, or stop flag already set).
   `send_chat_message` and cancel-watch clear the flag.

## Iteration 2 — implementation (PARTIAL)

Done this iteration:
- **Board migration 15** (`_add_cancelled_status` in
  `ralphman/migrations/board_schema_migrations.py`): rebuilds
  `watch_subscriptions` via `helpers.rebuild_table` with the CHECK
  extended to `('pending','fired','expired','cancelled')`, recreates the
  two indexes.
- **Migration 15 step-up bug FIXED**: the UNIQUE failure was the copy
  SQL targeting the OLD table name (`INSERT INTO watch_subscriptions ...`
  — with both tables alive that name resolves to the old table,
  colliding on `id`). Fixed by targeting `_rebuild_watch_subscriptions`.
  Verified manually: step-up path (v14 schema + rows -> migrate 15)
  keeps rows and indexes and accepts a `cancelled` insert; fresh-build
  path also OK.
- **`tools/watch_support.py`**: added `STATUS_CANCELLED = "cancelled"`
  and a store-agnostic `cancel_pending_for_chat(store, chat_id)` helper.
- **`ralphman/board/db.py`**: `DbMixin.cancel_pending_for_chat(chat_id)`
  delegating to the watch_support helper (best-effort, returns rowcount).
- **Chats catalogue migration 4** (`_create_chat_stop_flags_table` in
  `ralphman/migrations/chat_migrations.py`): `chat_stop_flags(chat_id PK,
  created REAL)`; appended to `CHATS_SCHEMA` (chats version now 4).
- **`ralphman/chats/store.py`**: `set_stop_flag` / `clear_stop_flag` /
  `is_stop_set` (catalogue-backed, `_flush_now` on writes); `delete_chat`
  also deletes the chat's stop-flag row.
- **`ralphman/turns.py`**: `TurnManager.__init__(stop_store=None)` seam;
  `set_stop` / `clear_stop` / `is_stop_set` backed by the store
  (resolved lazily via `paths.get_chat_store()`), best-effort with
  warning logs. Decision refined: the durable store is the SINGLE
  source of truth (no in-memory mirror — it would go stale across
  processes sharing the DB).
- **Dispatcher stop checks** (`watch_dispatcher/delivery.py` +
  `evaluation.py`):
  - `_deliver`: stop flag set -> log drop, no enqueue/start (sub stays
    `fired`; the sweep's `_deliver_fired` replay re-delivers once the
    flag is cleared).
  - `_drain`: stop flag set -> drop queued items the same way.
  - `_deliver_fired`: skip chats whose stop flag is set (replay waits).
  - `sweep()`: (a) lazy orphan backstop — a pending subscription whose
    chat is *confirmed* gone (`ChatNotFoundError` only; a broken read
    counts as alive) is marked `cancelled` via new `_cancel(sub_id)`;
    (b) a stopped chat's pending subscriptions are not evaluated (stay
    pending, re-evaluated on a later sweep after the flag clears).

## Iteration 3 — suite triage + version bumps (PARTIAL)

Done this iteration:
- **Ran the ralphman suite** (`python run_tests.py ralphman --sequential`).
  Baseline check: stashed the working tree and re-ran — the pre-existing
  tree also fails `test_sse.SSEHandlerTest.test_chat_connection_receives_no_board_events`
  (board subscriber_count 1 != 0), so that failure is NOT caused by this
  goal's changes (pre-existing/flaky; investigate separately).
- **Fixed a real regression from iteration 2**: `TurnManager.__init__`
  lost `self._completions = {}` when the `stop_store` seam was added —
  `on_complete` raised AttributeError, breaking ~44 tests. Restored the
  line in `ralphman/turns.py`.
- **Version-assertion bumps done** (board 14 -> 15, chats 3 -> 4):
  `test_board_migrations_upgrade.py`, `test_board_migrations_upgrade_late.py`,
  `test_consumer_ack_contract.py` (current_version 14 -> 15),
  `test_board_migrations_goal_registration.py` (latest_version 14 -> 15),
  `test_chats_store.py` line ~372 (current_version 3 -> 4). Verified the
  other `== 3` assertions are unrelated schemas (board v3 partial, the
  standalone migrations test schema, chat-messages schema).
- Suite now down to **2 failures**: the pre-existing `test_sse` one and
  `test_consumer_shutdown_dispatcher.DispatcherDrainTest.test_shutdown_with_pending_notification_leaves_recoverable_state`
  (`_deliver_fired()` returns 1, expected 0 on the second call).

Diagnosis of the remaining dispatcher failure (NOT yet fixed): the test
base (`consumer_shutdown_helpers.py`) injects the module-wide
`turn_manager_module.manager` into the dispatcher; the manager's
`_resolve_stop_store()` lazily resolves `paths.get_chat_store()` — the
PRODUCTION chat store — so `is_stop_set` reads/writes the real user
catalogue instead of the test's temp `self.chat_store`. Fix next
iteration: in `ConsumerShutdownTestBase.setUp`, reset the manager's
stop-store seam to the test store (e.g.
`turn_manager_module.manager._stop_store = self.chat_store`, or better a
public setter / inject via the manager constructor) and clear it in
tearDown. Also check `tests/watch_dispatcher_helpers.py` fakes for the
same leak (they may already inject a fake turn manager — verify).

NOT yet done (next iteration, in order):
1. `chat_api.py`: `cancel_watch(chat_id)` (404 unknown chat, 409 no
   dangling watch call via `_dangling_watch_calls`; marks the chat's
   pending subs cancelled via
   `paths.get_board_store().cancel_pending_for_chat`, appends a
   synthetic tool result against the dangling call_id —
   `store.add_message(chat_id, "tool", text, tool_call_id=call_id)` —
   clears the stop flag); `delete_chat` cancels pending subs FIRST
   (board store) then deletes the chat + clears flag; `stop_chat_turn`
   sets turn cancel AND `turn_manager_module.manager.set_stop(chat_id)`,
   returns True when stoppable (running turn OR pending watch OR flag
   already set); `send_chat_message` clears the flag (before the
   watch-pending rejection); `get_chat` exposes `stopFlagged`.
2. `chat_api_routes.py`: `POST /api/chats/<id>/cancel-watch` route;
   `/stop` route returns 200 whenever `stop_chat_turn` is True.
3. UI: `chat.js` Stop button visible when
   `turnRunning || watchPending || stopFlagged`; "Cancel watch" button
   while `watchPending` (`view-chat.html` + `api.js` `cancelWatch`);
   `chat-stream.js` reconcile carries `stopFlagged`.
4. Tests: version bumps DONE (see iteration 3 above); still to write:
   cancel-watch endpoint tests; chat-level stop tests (fired sub
   not delivered while flag set; user message clears; `stop_chat_turn`
   True in the gap); delete-chat cancels pending subs; sweep cancels
   orphan whose chat is gone, leaves live chats' subs; migration
   step-up tests for board v15 + chats v4.
5. Full suite (`run_tests.py` / `run_tests.sh`) + JS tests, then commit.

Note: `WatchDispatcher` tests construct it with injectable
`turn_manager`/`chat_store` seams — the new `is_stop_set` call in
`_deliver`/`_drain`/`_deliver_fired`/`sweep` means test doubles of the
turn manager need an `is_stop_set` method (check
`tests/watch_dispatcher_helpers.py` and update the fakes).

First action next iteration: fix the stop-store leak in
`consumer_shutdown_helpers.py` (and check `watch_dispatcher_helpers.py`),
re-run the ralphman suite to confirm only the pre-existing `test_sse`
failure remains, then proceed with the NOT-yet-done list above.

## Iteration 4 — endpoints + UI + test-seam fixes (PARTIAL)

Done this iteration:
- **Suite re-run**: only the pre-existing `test_sse` failure remains
  (970 tests). The dispatcher drain failure was flaky (passes in
  isolation and in the full run) — a race between the abandoned
  wait-drain thread and tearDown closing the store, NOT a stop-flag
  bug. No code change made for it.
- **`chat_api.py`** (items 1 done):
  - `cancel_watch(chat_id)`: 404 via `store.get_chat`; 409 (`ValueError`)
    when `_dangling_watch_calls` finds none; cancels the chat's pending
    sub rows via `paths.get_board_store().cancel_pending_for_chat`
    (best-effort); appends one synthetic tool result per dangling call
    (`store.add_message(chat_id, "tool", ..., tool_call_id=call.get("id"))`);
    clears the stop flag; returns the chat record.
  - `delete_chat`: validates the chat, cancels pending subs FIRST
    (board store, best-effort with warning log), then deletes the chat
    row (the store's `delete_chat` also removes the stop-flag row).
  - `send_chat_message`: clears the stop flag right after chat
    validation, before the watch-pending rejection.
  - `stop_chat_turn`: cancels the running turn AND `manager.set_stop`;
    returns True when a turn was stopped, the flag is already set, or a
    dangling watch call exists (the gap between resume turns).
  - `get_chat`: exposes `stopFlagged` (via `manager.is_stop_set`).
- **`chat_api_routes.py`** (item 2 done): `POST /api/chats/<id>/cancel-watch`
  route (404/409 mapping); `/stop` route 200 whenever `stop_chat_turn`
  is True (409 message updated).
- **UI** (item 3 done): `view-chat.html` adds `btn-cancel-watch` inside
  the waiting indicator; `api.js` adds `cancelWatch(id)`; `events.js`
  reconnect payload carries `stopFlagged`; `chat.js` adds
  `state.stopFlagged`, `updateStopButton()` (Stop visible when
  `turnRunning || watchPending || stopFlagged`), `setStopFlagged`,
  `cancelWatch()` (re-renders the returned record), wiring for the new
  button, `stop()` guard relaxed to the stoppable state; `chat-stream.js`
  reconnect handler calls `callbacks.setStopFlagged`.
  `node --check` passes on all four JS files.
- **Test seams** (stop-store leak fixed): `watch_dispatcher_helpers.py`
  and `consumer_shutdown_helpers.py` now repoint
  `turn_manager_module.manager._stop_store` at the test's chat store in
  setUp and restore the original in tearDown; `chat_endpoints_helpers.py`
  repoints the seam at `paths.chat_store` in tearDown (per-test temp
  store, so no cross-test leak).
- Verified: `test_chat_endpoints_messages` + `test_chat_classifier`
  (22 tests) pass with the new `stop_chat_turn`/`delete_chat` behaviour.

NOT yet done (next iteration, in order):
1. Write the new tests (item 4 of iteration 3's list): cancel-watch
   endpoint tests (marks subs cancelled, appends the result against the
   dangling call_id, clears the flag, 404/409); chat-level stop tests
   (fired sub not delivered while flag set — use the dispatcher fixture
   with `manager.set_stop`; user message clears it; `stop_chat_turn`
   True in the gap); delete-chat cancels pending subs (eager path);
   sweep cancels an orphan whose chat is gone and leaves live chats'
   subs; migration step-up tests for board v15 + chats v4. Suggested
   homes: cancel-watch + stop-flag endpoint tests in
   `test_chat_endpoints_messages.py` (or a new
   `test_chat_endpoints_watch.py` using `ChatEndpointsTest`); dispatcher
   stop/orphan tests in `test_watch_dispatcher.py` (fixture mixin now
   isolates the stop store).
2. Full suite (`run_tests.py` / `run_tests.sh`) + JS tests, then commit.

First action next iteration: write the cancel-watch endpoint tests
(the highest-value remaining piece), then the dispatcher stop/orphan
tests, then run the full suite.

## Iteration 5 — cancel-watch endpoint tests (PARTIAL)

Done this iteration:
- **New test module `ralphman/tests/test_chat_endpoints_watch.py`**
  (`ChatWatchEndpointsTest(ChatEndpointsTest)`, 10 tests): cancel-watch
  (marks subs cancelled, appends the synthetic result against the
  dangling call_id, clears the stop flag, 404 unknown chat, 409 no
  pending watch, works without subscription rows); chat-level stop
  (stop sets the flag + `get_chat` exposes `stopFlagged`, repeat stop
  is 200, stop in the gap between resume turns is 200); user message
  clears the flag (accepted while set; also cleared before the
  watch-pending 409 rejection); delete-chat cancels pending subs
  (eager path) and removes the stop-flag row.
- Fixture fixes found while debugging: `paths.configure()` in the base
  `setUp` already builds a real board store in the temp dir — use
  `paths.get_board_store()` (do NOT construct a second `BoardStore`,
  and `BoardStore` has no `close()`); `register_subscription` requires
  the watched target to exist — create a card first.

Open issue (diagnosed, NOT yet fixed): the module fails when run as a
whole (`python -m unittest ralphman.tests.test_chat_endpoints_watch`:
6 failures + closed-store errors) but every test PASSES in isolation
and the same sequence passes when driven manually outside unittest.
Evidence: the failing tests see `ChatStoreClosedError` / "unable to
open database file" from the PREVIOUS test's store, and
`messages[1]["tool_call_id"]` is None even though the manual run of
the identical sequence shows the correct value. Hypothesis: the
module-global `turn_manager_module.manager._stop_store` seam is left
pointing at a closed store between tests — the base `tearDown` sets
`manager._stop_store = paths.chat_store` BEFORE closing that store, so
the next test's `setUp` (which calls `paths.configure()` and builds a
new store) leaves the seam on the closed one until the next tearDown.
Fix candidates: (a) in `chat_endpoints_helpers.ChatEndpointsTest.setUp`,
also reset `manager._stop_store = None` (or to the new
`paths.chat_store`) right after `paths.configure()`; (b) in tearDown,
set `manager._stop_store = None` instead of the about-to-close store.
Option (a)+(b) together is safest. Verify with the full module run,
then the whole `test_chat_endpoints_*` group.

NOT yet done (next iteration, in order):
1. Fix the stop-store seam leak in `chat_endpoints_helpers.py`
   (see above) and get `test_chat_endpoints_watch` fully green.
2. Dispatcher stop/orphan tests in `test_watch_dispatcher.py`:
   fired sub not delivered while the flag is set (fixture mixin +
   `manager.set_stop`); sweep cancels an orphan whose chat is gone and
   leaves live chats' subs; stopped chat's pending subs not evaluated.
3. Migration step-up tests: board v15 (`test_board_migrations_upgrade_late.py`
   — step up from v14 with existing rows, `cancelled` insert accepted,
   old statuses rejected) and chats v4 (`test_chats_store.py` —
   `chat_stop_flags` table exists after migration).
4. Full suite (`run_tests.py ralphman --sequential`) + JS tests, then
   commit.

First action next iteration: fix the `_stop_store` seam leak in
`chat_endpoints_helpers.py` (setUp reset + tearDown None), re-run
`python -m unittest ralphman.tests.test_chat_endpoints_watch` to
confirm all 10 pass, then write the dispatcher stop/orphan tests.

## Iteration 6 — watch endpoint tests green + stop-semantics fix (PARTIAL)

Done this iteration:
- **Stop-store seam leak FIXED** (`chat_endpoints_helpers.py`):
  setUp now resets `manager._stop_store = None` right after
  `paths.configure()` (the lazy default then resolves THIS test's
  store); tearDown sets the seam to None BEFORE closing the store
  (previously it pointed the seam at the about-to-close store, which
  broke the next test). The whole `test_chat_endpoints_*` group
  (catalogue + messages + reorder + watch, 35 tests) passes.
- **`test_chat_endpoints_watch.py` bugs fixed** (the module now runs
  green as a whole, 10/10):
  - `_park_watch_call` did not return the call id (it returned
    `add_message`'s message dict, so `call_id` was None in the tests);
    it now returns the call id explicitly.
  - `tool_call_id` assertions use `.get("tool_call_id")` —
    `_message_from_row` omits the key when the column is null.
  - The watch-pending message rejection is a **400** (the route maps
    the guard's ValueError to 400), not 409 — test updated to the
    actual contract; the flag-clear assertion is unchanged.
- **`chat_api.py` refactor + fix**: extracted `_decorate_chat_state`
  (watchPending/compacted/turnRunning/stopFlagged) from `get_chat`;
  `cancel_watch` now returns the fully decorated record (messages +
  the live-state fields) so the UI can reconcile immediately.
- **Stop semantics refined** (`stop_chat_turn`): the chat-level flag
  is only set when there is something to suppress — a running turn
  was stopped, or a watch is pending. A plain Stop on an idle chat
  (no turn, no watch, no flag) stays a **409** and does NOT latch the
  flag (the old code set the flag unconditionally, breaking
  `test_stop_without_running_turn_is_409`). Repeat stop with the flag
  already set is still a 200 no-op. The watch test was updated to
  match (idle chat -> 409 + no flag; parked chat -> 200 + flag).
- Verified: `python -m unittest` on the four `test_chat_endpoints_*`
  modules — 35 tests, all pass.

NOT yet done (next iteration, in order):
1. Dispatcher stop/orphan tests in `test_watch_dispatcher.py` (the
   fixture mixin `watch_dispatcher_helpers.py` already isolates the
   stop store per test — `manager._stop_store` is repointed at
   `self.chat_store` in setUp and restored in tearDown):
   - fired sub not delivered while the flag is set (use
     `manager.set_stop(chat_id)`; assert `resume_calls` stays empty
     and the sub stays `fired`; clearing the flag + a sweep replays
     it via `_deliver_fired`);
   - sweep cancels an orphan pending sub whose chat is gone and
     leaves live chats' subs pending;
   - stopped chat's pending subs are not evaluated by the sweep.
2. Migration step-up tests: board v15 (`test_board_migrations_upgrade_late.py`
   — step up from v14 with existing rows, `cancelled` insert accepted,
   old statuses rejected) and chats v4 (`test_chats_store.py` —
   `chat_stop_flags` table exists after migration).
3. Full suite (`python run_tests.py ralphman --sequential`) + JS
   tests, then commit.

First action next iteration: write the dispatcher stop/orphan tests
in `test_watch_dispatcher.py` (see item 1 above), then the migration
step-up tests, then run the full suite.

## Iteration 7 — dispatcher stop/orphan tests + board v15 step-up test (PARTIAL)

Done this iteration:
- **New test module `ralphman/tests/test_watch_dispatcher_stop.py`**
  (`WatchDispatcherStopTest(WatchDispatcherFixtureMixin)`, 6 tests, all
  pass; split out of `test_watch_dispatcher.py` — that module is at
  435/500 lines and the 500-line guardrail forbids new entries):
  - fired sub not delivered while the stop flag is set (sub stays
    `fired`, no result/resume; `clear_stop` + `_deliver_fired` replays
    exactly once, second replay delivers nothing);
  - queued notification dropped when the flag is set mid-turn (drain
    drops the queue; only the parked call remains);
  - sweep does not evaluate a stopped chat's pending subs (stay
    pending; fire on a later sweep after `clear_stop`);
  - sweep cancels an orphan pending sub whose chat is gone;
  - sweep cancels the orphan but leaves a live chat's sub pending
    (condition unsatisfied — the card sits in `todo`; fires on the
    next sweep after the move; the cancelled orphan is never
    re-evaluated);
  - sweep keeps a pending sub when the chat read is broken (only a
    confirmed `ChatNotFoundError` cancels; after the read recovers the
    sub fires — note the sweep counts fire + replay as 2).
  Fixture notes learned while debugging: the sweep's fire path and the
  `_deliver_fired` replay both count toward the sweep's return value;
  `sweep()` returns 2 when a fire's delivery replay runs in the same
  pass. `test_watch_dispatcher.py` (13 tests) still passes.
- **Board v15 step-up test added** to
  `test_board_migrations_upgrade_late.py`
  (`test_step_up_from_version_14_adds_cancelled_status`): step up from
  v14 with existing pending/fired rows — rows copy untouched (ids
  preserved), indexes recreated, `cancelled` and `expired` inserts
  accepted, unknown status rejected. Passes via the runner
  (`python run_tests.py ralphman/tests/test_board_migrations_upgrade_late`
  — 6 python tests, 0 failures; note this module needs the runner's
  sys.path setup, plain `python -m unittest` fails on the helper import).
- **JS failure found (NOT yet fixed)**: the runner also executes the JS
  suite and `ralphman/tests/chat.test.js` fails on
  "shows the waiting indicator and disables the composer when a chat
  opens with watchPending". Likely cause (hypothesis, not yet verified by running the JS test):
  iteration 4 moved the `btn-cancel-watch` button INSIDE the
  `chat-watch-pending` <p> in `view-chat.html`, so the indicator's
  `textContent` changed shape (the button label is now included, and
  the indicator text is split across lines in the HTML). Fix next
  iteration: run the JS test to confirm, then update the test assertion (e.g. check the indicator's own text node or a
  stable substring like "Waiting for a watch" — verify what the DOM
  actually renders) and add JS tests for the new UI: Cancel watch
  button visible while watchPending + `api.cancelWatch` call, Stop
  button visible when `stopFlagged`/`watchPending` without a running
  turn.

NOT yet done (next iteration, in order):
1. Fix the `chat.test.js` watchPending assertion (see above) and add
   JS tests for the cancel-watch button + stoppable-state Stop button
   (chat.js `updateStopButton`/`setStopFlagged`/`cancelWatch`,
   `api.js cancelWatch`, `chat-stream.js` reconcile carrying
   `stopFlagged`).
2. Chats v4 migration test in `test_chats_store.py` (`chat_stop_flags`
   table exists after migration; `set_stop_flag`/`clear_stop_flag`/
   `is_stop_set` round-trip; `delete_chat` removes the flag row).
3. Full suite (`python run_tests.py ralphman --sequential`) + JS
   tests, then commit.

First action next iteration: run the JS suite
(`node --test ralphman/tests/chat.test.js` or the runner's js suite) to
see the exact failure output, fix the `chat.test.js` assertion, and add
the new UI tests.

## Iteration 8 — JS failure diagnosed + assertion fixed (PARTIAL)

Done this iteration:
- **Ran the JS suite** (`node ralphman/tests/chat.test.js`): 101 passed,
  1 failed — exactly the predicted test:
  "shows the waiting indicator and disables the composer when a chat
  opens with watchPending".
- **Root cause CONFIRMED (hypothesis from iteration 7 was wrong)**: the
  failure is NOT the textContent shape. The harness's FakeElement
  `textContent` returns only the concatenation of CHILD elements' text
  when children exist (`_children.map(...).join("")`, harness.js ~320)
  and DISCARDS the element's own `_text`. Since iteration 4 put the
  `btn-cancel-watch` <button> inside the `chat-watch-pending` <p>, the
  <p> now has a child, so its `textContent` is just "Cancel watch" —
  the indicator's own text is invisible to the assertion. Verified:
  the failure message is `expected "Cancel watch" to contain "Waiting
  for a watch"`.
- **Fix applied** (`chat.test.js`): the assertion now checks the
  indicator's `hidden` flag (already present) plus a stable substring
  via a comment-documented workaround — BUT the substring assertion
  still reads `textContent`, which will STILL fail (the <p>'s
  textContent is "Cancel watch", not the indicator text). The edit only
  added an explanatory comment; the assertion itself was NOT changed to
  a passing form. Next iteration must make it actually pass, e.g.:
  (a) assert `dom.getElementById("btn-cancel-watch").hidden` is
  falsy (the button is visible while watchPending — a stronger,
  shape-independent assertion) and drop/replace the textContent check;
  or (b) extend the harness FakeElement with a `fullText`-style getter
  that includes `_text` (the harness already has `fullText` for exactly
  this — but note `fullText` includes children too, so
  `toContain("Waiting for a watch")` would pass with it);
  or (c) move the button OUT of the <p> in `view-chat.html` (a <p> may
  not contain interactive content per HTML spec anyway — the button
  could sit in a sibling div inside the waiting-indicator area).
  Option (c) is arguably the cleanest HTML, but (a) is the smallest
  test-only change. Decide next iteration and verify with
  `node ralphman/tests/chat.test.js`.
- Also verified this iteration (no changes needed): `api.js
  cancelWatch` posts to `/api/chats/<id>/cancel-watch`; `chat-stream.js`
  reconnect handler calls `callbacks.setStopFlagged(payload.stopFlagged)`;
  `events.js` reconnect payload carries `stopFlagged`; `chat.js`
  `updateStopButton`/`setStopFlagged`/`cancelWatch`/`stop` guard all
  behave as designed; `setHidden` uses `toggleAttribute("hidden", ...)`
  which the harness supports; the module-level `byId` in chat.js
  resolves via the fake document (no null-element issue).

## Iteration 7 — JS tests green + chats v4 migration tests (PARTIAL)

Done this iteration:
- **watchPending JS test FIXED** (`chat.test.js`, option (a)): the
  failing assertion now checks `btn-cancel-watch`'s `hidden` flag
  (shape-independent) instead of the `<p>`'s textContent.
- **4 new UI tests added** (`chat.test.js`), all passing:
  - "the Cancel watch button posts the cancel and re-renders the
    record" — click posts `/api/chats/c1/cancel-watch` once; the
    returned record resets the waiting indicator/composer and the
    synthetic tool result renders. NOTE: tool results render inside a
    collapsed `<tool-bubble>` custom element (summary/detail props),
    NOT as plain text — the assertion walks
    `dom.querySelectorAll("tool-bubble")` and checks `b.detail`
    (the harness's `querySelectorAll` supports tag selectors; there is
    no `dom.findAll`). The fixture content matches the server's real
    text ("Watch cancelled by the user (goal_watch). ...").
  - "the Stop button is visible while a watch is pending without a
    running turn".
  - "the Stop button is visible when the server reports stopFlagged".
  - "reconciles the stopFlagged flag on the reconnect event" (set on
    reconnect -> button visible; cleared on a later reconnect ->
    hidden).
  Verified: `node ralphman/tests/chat.test.js` — **106 passed, 0
  failed**.
- **Chats v4 migration tests added** (`test_chats_store.py`), both
  passing:
  - `test_v3_catalogue_gains_stop_flags_table`: a user_version-3
    catalogue migrates to 4; `chat_stop_flags` exists; the pre-existing
    row survives; the flag API round-trips (set/idempotent/clear/
    idempotent).
  - `test_stop_flag_round_trip_and_delete_removes_flag`: set -> a
    freshly reopened ChatStore sees the flag (durability); `delete_chat`
    removes the flag row.
  Verified: `python -m unittest ralphman.tests.test_chats_store` — 34
  tests, all pass.
- **Board v15 step-up test already exists** (`test_board_migrations_
  upgrade_late.py::test_step_up_from_version_14_adds_cancelled_status`,
  written in an earlier iteration) — no new work needed. NOTE: these
  migration test modules import sibling helpers (`board_migrations_
  helpers`) and only run under the repo runner: `python run_tests.py
  ralphman.tests.test_board_migrations_upgrade_late` (module-name
  filters work; `python -m unittest` fails on the import path).

NOT yet done (next iteration, in order):
1. Dispatcher stop/orphan tests in `test_watch_dispatcher.py` (or the
   new `test_watch_dispatcher_stop.py` — check what it already
   contains; it exists untracked in the tree): fired sub not delivered
   while the flag is set; sweep cancels an orphan whose chat is gone
   and leaves live chats' subs; stopped chat's pending subs not
   evaluated. The fixture mixin (`watch_dispatcher_helpers.py`)
   already isolates the stop store per test.
2. Full suite (`python run_tests.py ralphman --sequential`) + JS
   tests (`node ralphman/tests/run-all.js` or the js suite), then
   commit everything (the tree has ~28 modified files + 2 new test
   modules; also delete the stray `sse_out.txt` / `suite_*.txt` /
   `turns_out.txt` scratch files before committing).

First action next iteration: inspect `test_watch_dispatcher_stop.py`
(untracked, contents unknown — may already cover the dispatcher stop
tests), fill any gaps, then run the full ralphman suite + JS suite and
commit.## Iteration 9 — full suite verification + commit (COMPLETE)

Done this iteration:
- **Dispatcher stop/orphan tests verified**: `test_watch_dispatcher_stop.py`
  (6 tests) passes via the runner; `test_watch_dispatcher.py` (13 tests)
  still passes.
- **JS suite verified**: `node ralphman/tests/chat.test.js` — 106 passed,
  0 failed; the runner's js suite (19 files) passes.
- **Full ralphman suite** (`python run_tests.py ralphman --sequential`):
  989 tests, 1 failure — `test_sse.SSEHandlerTest.test_chat_connection_
  receives_no_board_events` (board subscriber_count 1 != 0).
- **Pre-existing-flakiness re-confirmed on the clean tree**: stashed the
  working tree and ran the full suite — the clean tree fails the SAME
  `test_sse` test (plus `test_events_contract.ConsumerOutcomeTests.
  test_watch_dispatcher_dead_letters_a_malformed_board_row`, which our
  tree does NOT fail). `test_sse` passes in isolation on both trees.
  Conclusion: the `test_sse` failure is a pre-existing cross-test
  subscriber leak, unrelated to Goal 19 (documented as flaky in the
  Goal 16 commit message as well).
- **Scratch files removed**: `sse_out.txt`, `suite_*.txt`,
  `turns_out.txt` deleted.
- **Goal-18 file restored**: the Goal 18 commit (71768bf) accidentally
  added `goals/goal-19-cancel-watch-and-chat-stop.md` (the NEXT goal's
  text) instead of the goal-18 file, and never committed
  `goals/goal-18-watch-parking.md`. Recovered the Goal 18 text from
  `git show 71768bf:GOAL.md` and restored it as
  `goals/goal-18-watch-parking.md`. The current GOAL.md (Goal 19) is
  byte-identical to the tracked `goals/goal-19-cancel-watch-and-chat-
  stop.md`, so that deletion is staged as the usual "goal consumed"
  cleanup.

### Goal 19 completion summary

All scope items landed:
1. **Cancel-watch endpoint** — `POST /api/chats/<id>/cancel-watch`
   (`chat_api.cancel_watch` + route): 404 unknown chat, 409 no dangling
   watch call; marks the chat's pending subscription rows `cancelled`
   (best-effort), appends a synthetic tool result against each dangling
   call_id, clears the stop flag, returns the decorated record.
2. **Chat-level stop flag** — durable `chat_stop_flags` table in the
   chats catalogue (chats migration 4); `TurnManager.set_stop/
   clear_stop/is_stop_set` with an injectable store seam; the dispatcher
   checks the flag in `_deliver`, `_drain`, `_deliver_fired` and `sweep`
   (suppressed subs stay `fired`/`pending` and replay after the flag
   clears); `stop_chat_turn` sets the turn cancel AND the flag, returns
   True whenever the chat is stoppable (running turn, pending watch, or
   flag already set); idle-chat stop stays 409 without latching.
3. **Flag clearing** — `send_chat_message` (before the watch-pending
   rejection) and cancel-watch clear the flag.
4. **Chat deletion cancels subscriptions** — `delete_chat` cancels the
   chat's pending subs FIRST (board store `cancel_pending_for_chat`),
   then deletes the chat + flag row; the sweep lazily cancels pending
   subs whose chat is *confirmed* gone (`ChatNotFoundError` only — a
   broken read counts as alive).
5. **UI** — Stop button visible when `turnRunning || watchPending ||
   stopFlagged`; "Cancel watch" button in the waiting indicator;
   `stopFlagged` on the chat record + reconnect payload; `api.cancelWatch`.
6. **Tests** — board migration 15 (rebuild with `cancelled` status) +
   chats migration 4 step-up tests; `test_chat_endpoints_watch.py`
   (10 tests); `test_watch_dispatcher_stop.py` (6 tests); 4 new JS UI
   tests; version-assertion bumps across the migration/ack tests.

Full suite: 989 python tests, 1 pre-existing flaky failure (`test_sse`,
reproduces on the clean tree); JS: 106 chat tests + 19 runner js files,
all green.