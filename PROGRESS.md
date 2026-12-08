# Progress

## Iteration 1 (complete)

Implemented the full fix for the stuck "Thinking..." indicator.

### Changes

- **`ralphman/turns.py`**: `start_turn()` accepts an optional `on_error(turn,
  message)` callback; the worker's `BaseException` handler invokes it (guarded
  so a failing callback cannot crash the worker).
- **`ralphman/server.py`**:
  - `get_chat()` now includes `turnRunning` (from
    `turn_manager_module.manager.is_running(chat_id)`), so `GET /api/chats/<id>`
    carries authoritative turn state for reconnect reconciliation.
  - `send_chat_message()` passes an `on_error` that publishes `turn_error` on
    the event bus, so every exit path publishes exactly one terminal event
    (engine-emitted events are not duplicated: `run()`'s own handlers cover
    the normal paths, `on_error` only fires for exceptions escaping them).
- **`ralphman/static/js/events.js`**: the reconnect refetch payload now carries
  `turnRunning`; on refetch failure it retries up to 3 times (1s apart) before
  giving up (client-side safety net).
- **`ralphman/static/js/chat.js`**: subscribes to the stream's `"reconnect"`
  event: re-renders the refetched messages (deduped by seq via
  `renderMessages`) and reconciles the turn UI with `setTurnRunning(...)`;
  clears the "Thinking..." message when no turn is running.

### Tests added

- `tests/chat.test.js`: reconnect reconciles messages + turn UI (turn ended),
  reconnect with running turn keeps the UI, reconnect for other chats ignored.
- `tests/events.test.js`: reconnect payload carries `turnRunning` (false and
  true cases).
- `tests/test_turns.py`: `on_error` called with turn + message on worker
  exception; safe without `on_error`; not called on success.
- `tests/test_chat_endpoints.py`: `GET /api/chats/<id>` includes
  `turnRunning` (false → true → false across a turn); unexpected
  `BaseException` in the turn publishes exactly one `turn_error` on the bus.

### Verification

- `python -m unittest discover -s tests -p "test_*.py"`: 151 tests, OK.
- `node tests/run-all.js`: 11/11 files passed (chat 29, events 11, etc.).