# Progress

## CS1: extract chat-helpers.js — DONE

Created `ralphman/static/js/chat-helpers.js` (plain browser script,
board-helpers.js convention) holding the stateless chat helpers moved
out of `createChatModule` in chat.js:

- `toolResultSummary(content)` + `SUMMARY_MAX`
- `sortChats(chats)` — now takes the catalogue as a parameter
- `dropPosition(chats, dragId, targetId, below)` — catalogue and target
  id as parameters (was `(dragId, li, below)` reading `state.chats` and
  `li.dataset.chatId`); same-slot no-op logic unchanged
- `buildUsageReadout(usage)`
- `buildRoleLine(message, label)`
- `renderContextMeter(meter, usage)` + `CONTEXT_WARN_AT` /
  `CONTEXT_DANGER_AT` — meter element as first parameter
- `setItemTitle(button, titleSpan, title)`
- `chatTitle(chats, id)` — catalogue as first parameter

chat.js: moved functions deleted (replaced by pointer comments), call
sites updated (`sortChats(state.chats)` in the `chat_reordered` handler
and `reorderChat`; `renderContextMeter(el.chatContextMeter, ...)` in
the `context_usage`/`reconnect`/`syncPanels`/`open` paths;
`dropPosition(state.chats, drag.id, li ? li.dataset.chatId : null,
below)` in `onChatDrop`; `chatTitle(state.chats, id)` in `remove`).
No other logic touched; `state`, `el`, stream wiring and DnD handlers
left for CS2–CS4.

Load order: `<script src="js/chat-helpers.js">` added to
`static/partials/foot.html` immediately before `js/chat.js`;
`"chat-helpers.js"` added to the file list in `tests/load.js` in the
same position.

Verification: `node --check` on both files; full suite
(`python run_tests.py`) — VERDICT: PASS (python 70 modules / 1524
tests, js 18 files, 0 failures). chat.test.js untouched.
