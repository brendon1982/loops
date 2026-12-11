# Goal 56 progress

## Done

1. **Fix**: added `"context_usage"` to `KNOWN_EVENTS` in
   `ralphman/static/js/events.js` so `connect()` registers an
   EventSource listener for it and `dispatch("context_usage", ...)`
   reaches the chat.js subscriber.

2. **Reconnect reconciliation**:
   - `events.js` `refetchAttempt` now includes
     `contextUsage: chat.contextUsage || null` in the `reconnect`
     dispatch payload.
   - `chat.js` `reconnect` handler calls
     `renderContextMeter(payload.contextUsage || null)` (same
     discipline as the chat-open path).

3. **Regression tests**:
   - `events.test.js`: listener registered for every known chat event
     type (incl. `context_usage`); `context_usage` frame dispatched to
     subscribers; reconnect payload carries `contextUsage` (and null
     when the record has none).
   - `chat.test.js`: meter updates from a `context_usage` frame
     delivered through the REAL `createEventStream` + fake
     EventSource (the wiring the old streamStub tests bypassed);
     reconnect with `contextUsage` updates the meter; reconnect with
     null usage hides it.

## Verification

- `node ralphman/tests/run-all.js`: 12/12 files PASS (events 19,
  chat 64).
- `python run_tests.py`: PASS (65 python modules, 1417 tests,
  0 failures; js: PASS).

No backend changes. Existing meter rendering/thresholds/chat-open
reconciliation untouched.