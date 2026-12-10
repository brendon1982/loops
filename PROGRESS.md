# Progress

## Goal: Fix chat stream going dead (EventSource hijack, reconnect guard, turnRunning reconciliation)

### Status: COMPLETE

All three defects fixed, frontend-only (`ralphman/static/js/`), tests added and passing.

### Changes

1. **`ralphman/static/js/events.js` — stream kind tracking / attach guard**
   - Added `state.kind` (`"chat"` | `"channel"` | `null`), set by
     `connect()` / `connectChannel()` and cleared by `close()`.
   - `attach(chatId)` now only short-circuits when the live source is
     actually the chat stream for that id (`state.kind === "chat"`), so a
     same-id attach after a board `attachChannel()` re-creates the chat
     EventSource instead of hitting the stale guard.
   - `attachChannel(channel)` clears `state.chatId` (the single EventSource
     now carries the channel), so a later `attach()` never sees stale chat
     state; its guard compares `state.kind === "channel"` the same way.

2. **`ralphman/static/js/chat.js` — re-attach on view return**
   - `refresh()` (called by `nav.onShow("chat")` in main.js) re-attaches
     the stream to `state.selected` when a chat is selected. `attach()` is
     a no-op when the chat stream is already live, so this is cheap.

3. **`ralphman/static/js/chat.js` — turnRunning reconciliation safety net**
   - New `reconcile()`: while a chat is selected and the UI thinks a turn
     is running, refetches the chat via `api.getChat()`; if the server
     reports no running turn, re-renders messages (deduped by seq) and
     clears the thinking indicator / re-enables Send. Guards against a
     chat switch during the in-flight request and swallows transient
     fetch errors.
   - Wired to `setInterval(reconcile, 12000)` plus `window` `focus` and
     `visibilitychange` listeners in `wireStream()`.
   - `reconcile` exported from the module for tests.

### Tests

- `ralphman/tests/events.test.js`: added
  - "attaching the same chat after a board channel re-creates the stream"
    (the hijack regression),
  - "attaching the same chat while the chat stream is live is a no-op",
  - "attaching the same channel twice does not re-create the stream".
- `ralphman/tests/chat.test.js`: added
  - "refresh() re-attaches the stream to the selected chat" (view-return
    regression),
  - "refresh() does not attach the stream when no chat is selected",
  - three reconciliation-net tests (clears turnRunning + re-enables Send
    when the server says no turn; keeps the turn UI when the server says
    a turn is running; does not poll when no turn is running).

### Verification

- `node ralphman/tests/run-all.js`: 11/11 files, 0 failures.
- `python run_tests.py`: total PASS, 11/11 test files.
  (One transient `test_shutdown_drain` failure observed on the first full
  run; the test passes standalone and on rerun — pre-existing flake,
  unrelated to these frontend-only changes.)