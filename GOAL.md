# Fix: thinking indicator never clears when a turn's terminal event is missed

## Problem

After sending a chat message, the "Thinking..." indicator (and the Stop
button / disabled Send button) never goes away once the assistant reply
has arrived, even though the turn has clearly finished. The UI is left
stuck until the user switches chats or reloads the page.

## Root cause (from investigation)

The thinking indicator is only cleared by a `turn_completed`,
`turn_cancelled` or `turn_error` event arriving on the SSE stream
(`ralphman/static/js/chat.js`, `wireStream()`). If that event is missed,
nothing ever clears the indicator. There are three gaps that combine to
cause this:

1. **The reconnect refetch is a dead end.** `ralphman/static/js/events.js`
   `onReconnect()` refetches the chat and dispatches a `"reconnect"`
   event, but `chat.js` never subscribes to `"reconnect"` — no handler
   exists anywhere in the app code. The reconciliation path is a no-op.

2. **The refetch carries no turn state.** `GET /api/chats/<id>` returns
   the chat record plus messages only. It has no "is a turn running"
   field, so even a `"reconnect"` subscriber could not reconcile the
   turn UI from it.

3. **No terminal event on every exit path.** In `ralphman/server.py`
   `send_chat_message`'s `run()` wrapper, only `turn_error` is published
   for exceptions caught there. `ralphman/turns.py` `start_turn`'s
   `worker()` also catches `BaseException` and sets `turn.state =
   "error"` but publishes nothing — any exception outside the engine's
   emit path leaves the client with no terminal event at all.

Additionally, events published while the client's SSE connection is
down are lost (no replay; the server sends `Connection: close` so each
reconnect is a fresh subscription), and the client has no polling
fallback or timeout for the thinking indicator.

## Why the tests missed it

`ralphman/tests/chat.test.js` emits `turn_cancelled` / `turn_error`
directly via `streamStub.emit(...)`, and `ralphman/tests/events.test.js`
verifies the `"reconnect"` event is dispatched — but no test wires the
two together, and no test covers "terminal event missed / connection
dropped mid-turn".

## Required fix

1. **Reconcile on reconnect.** In `chat.js`, subscribe to the stream's
   `"reconnect"` event. On reconnect, re-render the refetched messages
   (dedupe by seq) and reconcile the turn UI against the server's
   authoritative turn state (see point 2).

2. **Expose turn state in the chat record.** Have `GET /api/chats/<id>`
   (and the reconnect refetch payload) include whether a turn is
   currently running for the chat, e.g. a `turnRunning` boolean derived
   from `turn_manager_module.manager.is_running(chat_id)`. The
   `"reconnect"` handler in `chat.js` should use it to call
   `setTurnRunning(...)` and clear the "Thinking..." message when no
   turn is running.

3. **Always publish a terminal event.** Ensure every exit path of a
   turn publishes exactly one terminal event:
   - `turns.py` `worker()`'s `BaseException` handler should publish
     `turn_error` (with the error message) on the bus, not just set
     `turn.state`.
   - Audit `server.py`'s `run()` wrapper so no exception path can end
     the turn without a published terminal event (avoid double-publishing
     when the engine already emitted one).

4. **Client-side safety net (optional but recommended).** Add a
   lightweight recovery so a missed terminal event cannot wedge the UI
   forever even if the reconnect refetch also fails — e.g. on
   `EventSource` reconnect, if the refetch fails, poll
   `GET /api/chats/<id>` a few times, or clear the turn UI when the
   server reports no running turn.

## Acceptance criteria

- After a normal turn completes, the "Thinking..." indicator, Stop
  button and disabled Send button all reset — including when the SSE
  connection dropped during the turn and reconnected afterwards.
- If the server raises an unexpected exception mid-turn, the client
  receives a terminal event (or reconciles via reconnect) and the
  indicator clears with an error message.
- Switching chats and reopening still resets the turn UI (existing
  behaviour preserved).
- New tests cover:
  - `chat.js` handling of the `"reconnect"` event (messages re-rendered,
    turn UI reconciled from `turnRunning`).
  - `turns.py` publishing `turn_error` on an unexpected worker exception.
  - `GET /api/chats/<id>` including the turn-running flag.
- All existing tests in `ralphman/tests/` continue to pass.

## Constraints

- Stdlib-only Python; no new dependencies.
- Keep the existing event-driven architecture (single shared EventSource,
  per-chat server-side subscription); do not revert to request/response
  polling as the primary mechanism.
