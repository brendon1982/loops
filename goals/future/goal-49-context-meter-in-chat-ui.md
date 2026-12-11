# Goal 49: Context meter in the chat UI

Depends on goal 48 (the `context_usage` event and the `contextWindow`
setting).

With usage flowing over the bus, show the user how much of the context
window the chat is consuming. Today a chat that hits its limit just
stops with a raw error; a visible meter gives the user time to react
(compact, or start a new chat — compaction itself is a later feature).

## What to build

1. **Meter in the chat header.** Subscribe to `context_usage` in
   `wireStream()` (`ralphman/static/js/chat.js`) and render a small
   meter, e.g. `Context: 42k / 128k (33%)`:
   - numbers formatted compactly (k for thousands);
   - neutral below ~70%, amber at ~70%, red at ~85%+ (thresholds as
     named constants);
   - updates in place on each event — no full re-render, no scroll
     jump (same discipline as the `chat_updated` rename handling).

2. **Reconcile on open / reconnect.** The meter must be correct after
   a refresh or SSE reconnect, not only after a live event:
   - `chat_api.get_chat` includes the latest usage — read it from the
     last assistant message's stored `usage` (goal 47) plus the
     `contextWindow` setting;
   - `chat.js` renders the meter from that on chat open, and live
     events override it afterwards.

3. **Hidden when unknown.** When no usage is available (new chat, or
   an endpoint that omits usage), the meter is hidden — no zeros, no
   "0%".

4. **Tests** (`chat.test.js`):
   - meter renders and updates from `context_usage` events, including
     the colour thresholds;
   - meter renders from the refetched chat record on open;
   - meter hidden when usage is absent.

## Constraints

- Presentation only: no changes to the event contract, the store, or
  the engine.
- Follow the existing `chat.js` patterns (stream subscriptions,
  in-place header updates); extend the test harness only if the fake
  DOM lacks a needed behaviour, minimally and in its existing style.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The open chat shows a live context meter that survives refresh and
  reconnect, hides when usage is unknown, and changes colour as the
  window fills.