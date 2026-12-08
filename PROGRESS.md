# Progress

## Iteration 1 — Investigation (complete)

Fixed the `hidden`-attribute CSS bugs (side menu navigation, empty confirm
dialog) by adding `[hidden] { display: none !important; }` to
`static/css/base.css`, with regression tests in `tests/css.test.js`.
Committed (`ce53b46`).

## Iterations 4–5 — SSE goal groundwork (complete)

- Created `ralphman/events.py` — thread-safe pub/sub `EventBus`
  (per-chat subscriber `queue.Queue`s, `subscribe`/`unsubscribe`/`publish`,
  drops subscribers on queue overflow, module-level `bus`).
- Created `ralphman/turns.py` — `TurnManager` with `Turn` (worker thread,
  `threading.Event` cancel flag, state `running|completed|cancelled|error`),
  `start_turn` (raises `TurnBusyError` on double-send), `stop_turn`,
  `is_running`, `running_chats`, `cancel_all`, `wait_all`; module-level
  `manager`.
- Deep inspection of all integration points done (chat_engine, server.py,
  chats.py, tools/registry.py, tools/run_command.py, JS modules, tests).

## Iteration 6 — Engine + tool cancellation + server wiring (complete)

### What was done
- **`ralphman/chat_engine.py`**: `run_chat_turn()` now accepts `emit(event_type,
  payload)` and `should_cancel()` callables (both optional, default no-ops).
  - Added `TurnCancelled` exception.
  - Every persisted message goes through a local `_add()` helper that emits a
    `message` event with the stored message (including `seq`).
  - Emits `turn_started` at the top, `turn_completed` after the final reply,
    `turn_cancelled` before raising `TurnCancelled`.
  - `should_cancel()` is checked at the loop top and between tool calls.
  - `cancel_check=should_cancel` is passed to `execute_tool`.
- **`tools/registry.py`**: `execute_tool()` accepts an optional `cancel_check`
  keyword and forwards it to `run_command`.
- **`tools/run_command.py`**: `run_command()` accepts an optional
  `cancel_check` keyword. The wait loop now polls in 0.25s slices against a
  deadline; when `cancel_check()` returns True it calls the existing
  `kill_tree()` and marks the result header `cancelled: true`. Timeout
  behavior is unchanged.

### What was done this iteration
- **Verified no regressions**: full `python -m unittest discover -s tests -q`
  passed (115 tests) with the engine/registry/run_command changes in place.
- **`server.py` wired to the bus and turn manager**:
  - `GET /api/events?chatId=<id>` SSE endpoint (`_serve_sse`): validates the
    chat (404/400), sends `text/event-stream` + `no-cache` headers, subscribes
    to `events.bus`, writes `event:`/`data:` frames, `: ping` heartbeat every
    `SSE_HEARTBEAT_SECONDS` (15s), exits on write failure or when the new
    module-level `sse_shutdown` event is set; unsubscribes in `finally`.
  - `send_chat_message()` now validates (empty text → ValueError, unknown
    chat → ChatNotFoundError), then spawns the turn via
    `turns.manager.start_turn` with `emit` → `events.bus.publish` and
    `should_cancel=turn.cancel.is_set`; worker sets turn state
    `completed|cancelled|error` and publishes `turn_error` on failure.
  - `POST /messages` returns **202** (was 200); 409 on `TurnBusyError`.
  - New `POST /api/chats/<id>/stop`: 200 `{ok, stopping}` if a turn was
    running, 409 if not, 404 for unknown chat.
  - `delete_chat()` rejects chats with running turns (409 via
    `TurnBusyError`, re-exported at module level).
  - `shutdown_all()` now calls `turns.manager.cancel_all()`, sets
    `sse_shutdown`, and `wait_all(timeout=5)` before closing the store.
  - `main()` sets `ThreadingHTTPServer.daemon_threads = True`.
- **`tests/test_chat_endpoints.py` updated for the async flow** (15 tests,
  all passing): `test_send_message_returns_202_and_turn_completes`,
  `test_double_send_while_turn_running_is_409` (also asserts stop → turn
  state `cancelled`), `test_stop_without_running_turn_is_409`,
  `test_stop_unknown_chat_is_404`, `test_delete_chat_with_running_turn_is_409`
  (then delete succeeds after stop), `test_turn_failure_marks_turn_error`
  (replaces the old 502 test). Added a `_wait_turn` polling helper.

## Iteration 7 — Client-side event stream + chat rework (in progress)

### What was done in iteration 7
- **`static/js/events.js` (new)**: `createEventStream({ api })` owns the
  single `EventSource` to `/api/events?chatId=<id>`. Lazy `attach(chatId)`
  (switching chats re-creates the stream), `subscribe(eventType, fn)` /
  `unsubscribe`, `close()`. On the stream's `open` event it refetches the
  chat via `api.getChat()` and dispatches a `reconnect` event with the
  fresh messages. Listeners are registered once per known event type
  (`message`, `turn_started`, `turn_completed`, `turn_cancelled`,
  `turn_error`) and dispatch through the handler registry.
- **`static/js/api.js`**: added `stopChatTurn(id)` → `POST /api/chats/<id>/stop`.
- **`static/js/chat.js`**: reworked for the event-driven flow.
  - `createChatModule` now takes a `stream` dep. `wireStream()` subscribes
    to `message` (append + dedupe by `seq` via `state.seenSeqs`),
    `turn_started` (show Stop, disable Send, "Thinking..." line) and
    `turn_completed`/`turn_cancelled`/`turn_error` (hide Stop, message
    line, `refresh()`).
  - `send()` posts (202), clears the input, sets the turn-running UI; no
    longer awaits the full turn. New `stop()` calls `api.stopChatTurn`.
  - `open()` attaches the stream to the chat and resets turn UI;
    `syncPanels()` detaches the stream and clears state when no chat is
    selected. `renderMessages()` resets the seen-seq set.
  - `state.sending` replaced by `state.turnRunning` + `state.seenSeqs`.
- **`static/partials/view-chat.html`**: added `<button id="btn-stop-chat"
  class="danger" hidden>Stop</button>` next to Send.
- **`static/partials/foot.html`**: loads `js/events.js` after `api.js`.

### What was done in iteration 8 (this iteration)
- **`chat_engine.py`**: `message` events now wrap the stored message with
  `chatId` (`emit("message", dict(message, chatId=chat_id))`) so client
  subscribers can filter by chat — previously the payload lacked `chatId`
  and chat.js's filter would have dropped every message event.
- **`tests/load.js`**: added `events.js` to the module list and exported
  `createEventStream`; added a minimal fake `window` (with `listeners` +
  `addEventListener`) and a default `EventSource` stub that throws (tests
  install their own fake before booting).
- **`static/js/main.js`**: creates the stream (`createEventStream({ api })`),
  passes it as `stream` in `deps`, adds `btnSendChat`/`btnStopChat` to the
  `el` map, and closes the stream on `pagehide` via
  `window.addEventListener("pagehide", ...)`.
- **`tests/chat.test.js`**: `setup()` now builds a stream stub (records
  `attach()` calls, `emit(type, payload)` dispatches to the chat module's
  subscribers) and passes it to `createChatModule`; `el` map includes
  `btnSendChat`/`btnStopChat`.

### What was done in iteration 9 (this iteration)
- **`tests/chat.test.js` rewritten for the event-driven flow**:
  - "sending a message posts it and shows the turn-running UI": POST
    returns 202, input cleared, nothing rendered yet, Stop visible /
    Send disabled / "Thinking..." line.
  - "renders messages as stream events arrive, deduped by seq": emits
    `message` events via the stream stub (incl. a foreign-chat event and
    a replayed seq) and asserts append + dedupe.
  - "turn lifecycle events drive the Stop button and message line":
    `turn_cancelled` and `turn_error` hide Stop and set the message line.
  - "the Stop button asks the server to cancel the running turn": asserts
    a `POST /api/chats/c1/stop` fetch on Stop click.
- **`tests/events.test.js` (new, 10 tests)**: fake `EventSource` class;
  covers lazy attach (no stream until attach), one EventSource per
  attached chat with the right URL, `attach(null)` closes, chat switching
  re-creates the stream, payload dispatch to subscribers, unsubscribe,
  throwing-handler isolation, reconnect refetch dispatching `reconnect`
  with fresh messages, failed refetch swallowed, and `close()`.
- **Verified**: `node tests/chat.test.js` 22/22, `node tests/events.test.js`
  10/10, and full `node tests/run-all.js` → **11/11 test files passed**
  (main.test.js boots fine with the pagehide/EventSource wiring).

### Current state
- Client side complete and green: all JS tests pass, including the new
  event-driven chat tests and the events stream tests.
- Server side complete and green (iteration 6): 15 endpoint tests OK.
- No dedicated Python tests yet for `events.py`, `turns.py`, or the SSE
  handler (`server.py` `_serve_sse`, `SSE_HEARTBEAT_SECONDS`,
  `sse_shutdown`).

## Iteration 10 — Python tests for events/turns/SSE (complete)

### What was done this iteration
- **`tests/test_events.py` (new, 8 tests)**: publish delivery, per-chat
  isolation, multiple subscribers, unsubscribe (incl. idempotent/unknown
  chat), overflow drops the slow subscriber (bus never blocks the
  publisher — with `max_queue_size=2` and 5 publishes both queues cap at
  2 and the chat ends up with 0 subscribers), publish with no
  subscribers is a no-op, and a concurrent publish/subscribe stress test.
- **`tests/test_turns.py` (new, 8 tests)**: event ordering for a plain
  reply (`turn_started, message, message, turn_completed`) and with a
  tool call (6 events), `message` events carry `seq` + `chatId`, stop
  cancels between steps (cancel set during an in-flight model call →
  turn state `cancelled`, last event `turn_cancelled`, tool never ran),
  `stop_turn` on an idle chat returns False, `TurnBusyError` on
  double-send (and a new turn may start after the first ends), worker
  exception marks the turn `error` with the message, `cancel_all` /
  `running_chats` / `is_running`.
- Fixed two test bugs found while running: a leftover `cancel` parameter
  reference in `_body`, and a `wait_all` race (the manager's worker
  catches exceptions itself, so `turn.state` stays `running` unless the
  test's `_body` sets it — tests now join `turn.thread` directly).

- **Fixed `test_double_send_raises_turn_busy`**: the old version started a
  second turn whose body joined its own thread (deadlock → timeout →
  turn stuck `error`). Now it joins the first turn's thread, asserts
  `completed`, then starts a trivial second turn and joins it. 16/16
  `test_events` + `test_turns` pass.
- **`tests/test_sse.py` (new, 5 tests)**: exercises
  `RalphManHandler._serve_sse` directly with a `FakeHandler` stub
  (`path`, `wfile`, `send_response`/`send_header`/`end_headers` no-ops,
  `_send_error_json` recorder) and a `FakeWFile` (BytesIO with an
  optional fail-after-N-writes → BrokenPipeError). Covers: missing
  `chatId` → 400, unknown chat → 404, event frames + `: ping`
  heartbeat written (with `SSE_HEARTBEAT_SECONDS` monkeypatched to
  0.05s) and subscriber cleanup on exit, clean exit on write failure
  (BrokenPipeError), and exit when `sse_shutdown` is set. Tests wait
  for the handler thread to subscribe (`bus.subscriber_count`) before
  publishing to avoid a race. All 5 pass.

### Current state
- Python: `test_events.py` (8) + `test_turns.py` (8) + `test_sse.py` (5)
  all green; 15 endpoint tests, engine tests green.
- JS: all 11 test files green (iteration 9).
- Not yet run this iteration: the full Python suite
  (`python -m unittest discover -s tests -q`) and the JS harness
  (`node tests/run-all.js`) as a final combined check.

## Iteration 11 — Final verification + commit (complete)

- Full Python suite: `python -m unittest discover -s tests -q` → **140
tests, OK**.
- JS harness: `node tests/run-all.js` → **11/11 test files passed**.
- Committed all workspace changes (SSE goal implementation + tests).

Goal fully achieved; all acceptance criteria verified.