# Goal 56: Wire `context_usage` into the client event stream (meter never updates live)

Depends on nothing. Frontend-only change (`ralphman/static/js/events.js`
+ optionally `chat.js` + JS tests). The server side is verified correct.

## The bug

The chat header's context meter (goal 49) never updates during a live
turn, even though the server publishes a `context_usage` event after
every model call and the frame is confirmed arriving in the browser
(DevTools EventStream tab).

Root cause: `static/js/events.js` keeps a `KNOWN_EVENTS` allowlist
(lines ~15-18) and `connect()` registers an EventSource listener only
for the types in that list:

```js
const KNOWN_EVENTS = [
  "message", "turn_started", "turn_completed", "turn_cancelled", "turn_error",
  "duplicate_warning", "duplicate_blocked", "chat_updated",
];
```

`context_usage` is missing, so no listener is ever attached for it and
`dispatch("context_usage", ...)` never runs — the `chat.js` subscriber
(`stream.subscribe("context_usage", ...)`) is registered in the handler
registry but never fed. SSE frames with no registered listener are
silently dropped by the browser.

Why it looks like it sometimes works: the meter is reconciled when a
chat is opened (`get_chat` returns `contextUsage`, goal 49), so it
shows the value from chat-open time and then goes stale for the rest
of the session.

## Verified-correct server side (do not touch)

- `chat_engine._emit_context_usage` emits after every model call
  (covered by `test_chat_engine.py`: one event per model call).
- `sse.py` writes frames generically (`event: <type>\ndata: <payload>`),
  no filtering.
- `chat_api.get_chat` carries `contextUsage` for open/reconnect
  reconciliation.

## What to build

1. **The fix**: add `"context_usage"` to `KNOWN_EVENTS` in
   `static/js/events.js`.

2. **Reconnect reconciliation** (recommended, same change): the
   `reconnect` dispatch payload in `events.js` (`refetchAttempt`)
   carries only `{chatId, messages, turnRunning}` — not
   `contextUsage` — and `chat.js`'s `reconnect` handler does not
   re-render the meter. After a dropped SSE connection the meter keeps
   its stale value until the user switches chats and back. Include
   `contextUsage` in the reconnect payload (the refetched chat record
   already carries it) and call `renderContextMeter(chat.contextUsage
   || null)` in the `reconnect` handler, same discipline as the
   chat-open path.

3. **Regression test** — the existing `chat.test.js` meter tests emit
   via `streamStub.emit` directly, bypassing `events.js`, which is why
   they never caught this. Add coverage that goes through the real
   wiring:
   - Assert the EventSource (harness fake) gets a listener registered
     for `context_usage` on connect — i.e. every type in
     `KNOWN_EVENTS` is wired, or at minimum that a `context_usage`
     frame delivered to the fake EventSource reaches
     `renderContextMeter`.
   - If the harness fake EventSource cannot deliver synthetic frames,
     extend it minimally to allow dispatching a named event to its
     registered listeners.
   - For the reconnect change: a test that a `reconnect` dispatch
     carrying `contextUsage` updates the meter.

## Constraints

- No backend changes: no engine, bus, SSE, or API changes.
- Do not disturb the existing meter rendering, thresholds, or the
  chat-open reconciliation path.
- Note: goal 62/63 (browser-faithful `children` harness) may be in
  flight — follow its conventions if touching harness or app DOM code.

## Definition of done

- A `context_usage` frame arriving on the SSE stream updates the
  header meter in place during a live turn (no chat switch needed).
- After an SSE reconnect, the meter reconciles from the refetched
  record instead of keeping a stale value.
- New tests cover the events.js wiring for `context_usage` and the
  reconnect reconciliation; existing meter tests stay green.
- `node ralphman/tests/run-all.js` green (modulo goal 62/63's
  expected-red state if in flight); `python run_tests.py` green.