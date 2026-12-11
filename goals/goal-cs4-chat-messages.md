# Goal CS4: extract chat-messages.js (message rendering)

Fourth and final goal of the chat.js split series (CS1–CS4). Depends
on CS1–CS3 (all landed).

This goal moves the **message thread rendering** out of chat.js into
`ralphman/static/js/chat-messages.js`, leaving chat.js as the
orchestrator (state, CRUD, composer, wiring).

## What to build

1. **Create `ralphman/static/js/chat-messages.js`** exposing
   `createChatMessagesModule(deps)` with explicit deps:
   `{ el, state, callbacks }` where `callbacks` include
   `scrollBottom`-adjacent behaviour if needed (isAtBottom/scrollBottom
   are dom.js globals — call them directly, no dep needed) and
   anything else chat.js-specific that survived CS1–CS3.
2. **Move into chat-messages.js**:
   - `appendMessage(message)` — including the three role branches
     (assistant-with-tool_calls, tool result with the compacted
     marker, plain user/assistant) and the stick-to-bottom logic.
   - `renderMessages(messages)` — the full re-render that resets the
     seq tracker and lands at the bottom.
   - `buildCollapsibleBubble(message, roleLabel, summaryText,
     detailText)` — the <tool-bubble> wrapper with the expandedSeqs
     restore/track logic.
   - `buildMessageBody(message)` — the Markdown-vs-plain-text branch
     (renderMarkdown for assistant prose; never raw innerHTML).
   - The `state.seqTracker` and `state.expandedSeqs` fields stay in
     chat.js's shared `state` object (passed by reference; the reset
     and clear calls in syncPanels/open keep working).
3. **chat.js** keeps: state, element map, `refresh`, `syncPanels`,
   `open`, `create`, `remove`, `send`, `stop`, `setTurnRunning`,
   `setMessage`, the list and stream wiring (CS2/CS3), and the
   `registerView` call. Target: chat.js under ~350 lines.
4. **Load order**: add `<script src="js/chat-messages.js"></script>`
   to `ralphman/static/partials/foot.html` after chat-stream.js and
   before chat.js; add `"chat-messages.js"` to the file list in
   `ralphman/tests/load.js` in the same position. Export
   `createChatMessagesModule` via `__exports` in load.js if tests
   need it.
5. **Final sweep**: after the move, re-read chat.js top to bottom and
   tidy the header comment so it describes what remains (orchestrator:
   state, CRUD, composer, wiring) and points at the three satellite
   files. Update the module-map comment if one exists.

## Constraints

- No behaviour changes: seq dedupe, expansion-state restore,
  stick-to-bottom pinning, Markdown rendering discipline, and the
  compacted marker must all survive verbatim.
- Full test suite must pass (`python run_tests.py`) — chat.test.js
  covers message rendering, tool bubbles, Markdown and dedupe
  heavily; it must not need edits.

## Definition of done

- chat-messages.js exists; chat.js is under ~350 lines and contains
  only the orchestrator; behaviour identical.
- foot.html and tests/load.js updated.
- Full test suite passes.
- PROGRESS.md updated; commit with message starting "CS4:".