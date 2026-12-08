# Goal

Stream chat updates to the browser via Server-Sent Events (message
granularity, not token streaming) and let the user stop the currently
running chat turn, with proper lifecycle management of client-side and
server-side connections. Stay dependency-free: stdlib on the server,
native browser APIs on the client.

## Background (already investigated — do not re-investigate)

Current chat flow:

* `POST /api/chats/<id>/messages` in `ralphman/server.py` calls
  `send_chat_message()` → `chat_engine.run_chat_turn()` **synchronously
  in the request thread**. The client (`ralphman/static/js/chat.js`
  `send()`) awaits the entire turn — every model round-trip plus every
  tool execution — before rendering anything. A turn with several tool
  calls can take minutes with zero feedback.
* `run_chat_turn()` in `ralphman/chat_engine.py` is a `while True` loop:
  model call → maybe tool calls → repeat. It already calls
  `store.add_message()` at every natural emission point (user message,
  assistant-with-tool-calls, each tool result, final reply), and
  `chat_fn` is injectable for tests.
* Messages are persisted with a monotonic `seq` (`ralphman/chats.py`),
  a natural event id for dedupe/replay.
* The server is `ThreadingHTTPServer` (one thread per connection), so a
  held-open SSE connection does not block other requests.
* `ChatStore` uses cached per-chat connections opened with
  `check_same_thread=False`, so a worker thread writing while request
  threads read is already supported.
* `tools/run_command.py` already has `kill_tree()` for killing a
  command's process tree.
* `ralph/api.py` `api_request()` uses blocking `urllib.request.urlopen`
  (600s timeout, retry loop). It cannot be cleanly interrupted without
  closing the socket.

Key design decisions (settled):

* **One global SSE stream** (`GET /api/events`) multiplexing all chats,
  with `chatId` on each event — not per-chat streams. One connection,
  no churn when switching chats.
* **Turns move to worker threads.** `POST /messages` returns 202
  immediately; at most one running turn per chat (409 on double-send).
* **Cancellation granularity:** a cancel flag checked between engine
  steps (loop top, between tool calls) plus killing in-flight tool
  subprocesses via `kill_tree()`. An in-flight model request in
  `ralph/api.py` is allowed to run to completion in v1 — do NOT attempt
  socket-level interruption of `urlopen` in this goal.
* **Reconnect handling:** `EventSource` auto-reconnects natively; on
  (re)connect the client refetches the affected chat via
  `GET /api/chats/<id>` and reconciles by `seq`. No `Last-Event-ID`
  replay needed.
* **Heartbeats:** send a `: ping` comment every ~15s; a write failure
  (`BrokenPipeError`/`ConnectionResetError`) means the client is gone —
  unsubscribe and exit the handler thread.
* `BaseHTTPRequestHandler`'s HTTP/1.0 default is fine for SSE as long as
  no `Content-Length` is sent and the stream is flushed. No need to
  change `protocol_version`.

## Required changes

1. **`ralphman/events.py` (new)** — thread-safe pub/sub event bus:
   per-chat subscriber queues (`queue.Queue` per subscriber, guarded by
   a lock). API: `subscribe(chat_id)`, `unsubscribe(...)`,
   `publish(chat_id, event_type, payload)`. ~60 lines, stdlib only.
2. **`ralphman/turns.py` (new)** — turn manager: tracks at most one
   running turn per chat; holds the worker thread, a `threading.Event`
   cancel flag, and turn state (`running | completed | cancelled |
   error`). `start_turn()` spawns the worker; `stop_turn(chat_id)` sets
   the cancel flag.
3. **`ralphman/chat_engine.py`** — instrument `run_chat_turn()`:
   accept a callback (or emit via the bus) so every persisted message
   emits a `message` event with its `seq`; emit `turn_started`,
   `turn_completed`, `turn_error`, `turn_cancelled`. Accept a
   `should_cancel` callable, checked at the loop top and between tool
   calls; wire cancellation into tool execution so `run_command`
   subprocesses are killed via the existing `kill_tree()`.
4. **`ralphman/server.py`**
   - `GET /api/events`: SSE endpoint — `Content-Type: text/event-stream`,
     `Cache-Control: no-cache`, subscribe, loop pulling from the queue
     with a timeout, write `event:`/`data:` frames, heartbeat comment on
     timeout, exit on write failure or shutdown flag.
   - `POST /api/chats/<id>/messages` becomes async: validate, reject if
     a turn is already running (409), spawn the worker, return 202.
   - `POST /api/chats/<id>/stop`: set the cancel flag; 200 if a turn
     was running, 409 if not.
   - Guard `delete_chat` against chats with running turns (cancel first
     or reject).
   - Set `daemon_threads = True` on the server; extend `shutdown_all()`
     to cancel all running turns and flip the SSE drain flag.
5. **`ralphman/static/js/events.js` (new, or extend `api.js`)** — owns
   the single `EventSource`, dispatches by `chatId`, refetches the
   affected chat on reconnect, exposes a tiny subscribe API. Close the
   stream on `pagehide`.
6. **`ralphman/static/js/chat.js`** — `send()` no longer awaits the full
   turn: post, show a "thinking" indicator, render messages as
   `message` events arrive (append/dedupe by `seq`). Show a **Stop**
   button while a turn is running; hide it on
   `turn_completed`/`turn_error`/`turn_cancelled`.
7. **`ralphman/static/js/main.js`** — create the event stream at
   startup; close on `pagehide`.
8. **Tests**
   - Event bus: subscribe/publish/unsubscribe, subscriber removal on
     queue overflow.
   - Turn manager: fake `chat_fn` (injection point exists), assert
     event ordering, assert stop cancels between steps, assert 409 on
     double-send and on delete-during-turn.
   - SSE handler: heartbeat emission, clean exit on write failure.
   - Client: extend the existing JS harness (`ralphman/tests/`) to test
     the chat module's event-driven rendering with a stubbed stream.

## Out of scope

* Token-level streaming (no changes to `ralph/api.py`'s request/response
  model).
* Socket-level interruption of an in-flight model request.
* Migrating the existing `setInterval` polling (feeder log/status) to
  the event stream.

## Acceptance criteria

- Sending a chat message returns immediately; assistant and tool
  messages appear in the UI as each one is persisted, without a page
  refresh.
- A Stop button appears while a turn runs; clicking it cancels the turn
  at the next step boundary, kills any in-flight `run_command`
  subprocess, and the UI shows the turn as cancelled.
- Sending a second message while a turn is running returns 409;
  deleting a chat with a running turn is rejected (or cancels first).
- Closing the browser tab causes the server's SSE handler thread to
  exit within one heartbeat interval (~15s), with no leaked threads.
- Server shutdown (Ctrl-C) cancels running turns, drains SSE handlers,
  and exits cleanly.
- No new dependencies anywhere: stdlib only on the server, native
  `EventSource` on the client.
- Existing tests still pass: `cd ralphman && python -m pytest tests/ -q`
  and the JS test harness, including the new tests.
