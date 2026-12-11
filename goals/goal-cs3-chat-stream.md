# Goal CS3: extract chat-stream.js (event wiring + reconcile)

Third goal of the chat.js split series (CS1–CS4). Depends on CS1 and
CS2 (both landed; chat.js is smaller and the helpers are globals).

This goal moves the **event-stream wiring and the turn-state safety
net** out of chat.js into `ralphman/static/js/chat-stream.js`.

## What to build

1. **Create `ralphman/static/js/chat-stream.js`** exposing
   `createChatStreamModule(deps)` with explicit deps (board-helpers
   convention): `{ el, state, api, stream, callbacks }` where
   `callbacks` are the chat.js functions the stream handlers drive:
   `appendMessage`, `setTurnRunning`, `setMessage`,
   `renderContextMeter` (now the parameterised global from CS1),
   `renderMessages`, `renderList`, `refresh`.
2. **Move into chat-stream.js**:
   - `wireStream()` — every subscription: `message`, `turn_started`,
     `duplicate_warning`, `duplicate_blocked`, the
     `turn_completed/turn_cancelled/turn_error` loop, `context_usage`,
     `chat_updated`, `chat_reordered`, `reconnect`.
   - `reconcile()` and the `RECONCILE_INTERVAL_MS` constant, plus the
     focus / visibilitychange / setInterval safety-net listeners
     currently registered at the end of wireStream.
   - All the existing comments explaining the duplicate-ladder lines,
     the missed-terminal-event safety net, and the reconnect
     reconciliation move with the code.
3. **chat.js** keeps state, the list wiring (CS2), message rendering
   (until CS4), CRUD/composer actions, and `registerView`. Its
   `wire()` calls the stream module's wiring instead of the old
   `wireStream`.
4. **Load order**: add `<script src="js/chat-stream.js"></script>` to
   `ralphman/static/partials/foot.html` after chat-list.js and before
   chat.js; add `"chat-stream.js"` to the file list in
   `ralphman/tests/load.js` in the same position. Export
   `createChatStreamModule` via `__exports` in load.js if tests need
   it.

## Constraints

- No behaviour changes. The subscription order and the per-event
  chatId guards must survive verbatim. The reconcile interval, the
  3000ms "Turn stopped." clear delay, and the stale-selection guards
  inside reconcile are all load-bearing for existing tests.
- `state` stays a single shared object in chat.js, passed by
  reference.
- Do not move message rendering or the list (CS2/CS4 own those).
- Full test suite must pass (`python run_tests.py`) — chat.test.js
  covers stream events, reconnect, duplicate warnings and reconcile
  heavily; it must not need edits.

## Definition of done

- chat-stream.js exists; chat.js no longer defines wireStream or
  reconcile; behaviour identical.
- foot.html and tests/load.js updated.
- Full test suite passes.
- PROGRESS.md updated; commit with message starting "CS3:".