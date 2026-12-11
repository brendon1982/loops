# Progress

## CS3: extract chat-stream.js — DONE

- Created `ralphman/static/js/chat-stream.js` exposing
  `createChatStreamModule(deps)` with deps `{ el, state, api, stream,
  callbacks }`. `callbacks` carries `appendMessage`, `setTurnRunning`,
  `setMessage`, `renderContextMeter`, `renderMessages`, `renderList`,
  `refresh`, plus `updateListItemTitle` (chat-list's in-place title
  patch, passed through from chat.js since the chat_updated handler
  needs it).
- Moved verbatim: `wireStream()` (all subscriptions: message,
  turn_started, duplicate_warning, duplicate_blocked, the
  turn_completed/turn_cancelled/turn_error loop, context_usage,
  chat_updated, chat_reordered, reconnect), `reconcile()`,
  `RECONCILE_INTERVAL_MS` (12000), and the focus / visibilitychange /
  setInterval safety-net listeners — with all original comments
  (duplicate-ladder, missed-terminal-event safety net, reconnect
  reconciliation).
- chat.js: removed wireStream/reconcile/RECONCILE_INTERVAL_MS;
  constructs `streamModule` after the list module; `wire()` calls
  `streamModule.wireStream()`; the returned module exposes
  `reconcile: streamModule.reconcile` (chat.test.js calls
  `chat.reconcile()` directly).
- Load order: `chat-stream.js` added to `foot.html` after
  chat-list.js and before chat.js; same position in `tests/load.js`
  file list; `createChatStreamModule` exported via `__exports`.
- Full suite: `python run_tests.py` → VERDICT: PASS (70 python
  modules, 1524 tests, 18 JS files, 0 failures). chat.test.js needed
  no edits.