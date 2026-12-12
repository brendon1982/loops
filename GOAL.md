# Goal 67: Lazy windowed rendering for the chat thread (reverse scroll)

Chat threads can grow to thousands of messages after compaction cycles.
Rendering all of them into the DOM at open time is the source of the
scroll/render lag. This goal implements a client-side-only lazy window:
the full transcript stays in memory, but only the most recent window of
messages is rendered initially, and older chunks are rendered on demand
as the user scrolls up ("reversed infinite scroll" — no server changes,
no API changes, no new dependencies).

Explicitly OUT of scope: DOM trimming/virtualization (removing rendered
chunks with spacers). The window only grows. Trimming may be a future
goal if measurement shows the growing DOM is still a problem.

## Current behavior (read this first)

- `ralphman/static/js/chat.js` — `open(id)` fetches the whole chat via
  `api.getChat(id)` and calls `renderMessages(chat.messages)`. The
  messages array is NOT retained; the DOM is the only record.
- `ralphman/static/js/chat-messages.js` — `renderMessages(messages)`
  clears `el.chatMessages` and appends every message oldest-to-newest
  via `appendMessage`, then `scrollBottom()`. `appendMessage` handles
  live streaming: seq dedupe via `state.seqTracker`, stick-to-bottom
  via `isAtBottom`/`scrollBottom` (dom.js, 40px threshold), decided
  BEFORE appending.
- `state.expandedSeqs` (chat.js) is seq-keyed, so expansion state
  survives any re-render for free.
- `chat-stream.js` has a reconnect refetch path that calls
  `renderMessages` with the full list.
- `syncPanels()` in chat.js clears the thread when no chat is selected.

## Design

### 1. Retain the transcript in state

Add `state.allMessages` (array) and `state.renderedFrom` (index of the
oldest currently-rendered message, or 0 when everything is rendered).
`renderMessages(messages)` stores the array in `state.allMessages`
before rendering. Reset both in `syncPanels()` alongside the existing
`seqTracker.reset()` / `expandedSeqs.clear()`.

### 2. Windowed initial render

`renderMessages` renders only the LAST `WINDOW = 100` messages
(oldest-to-newest within the window), sets `state.renderedFrom` to the
index of the first rendered message, and keeps the existing
`scrollBottom()` pin. The user still lands at the bottom of the chat.

Refactor `appendMessage` so the node-building logic can be reused for
prepending: extract a `buildMessageNode(message)` that returns the
wrapper div without appending it, and have `appendMessage` call it.
Prepending uses the same builder so a prepended message renders
identically to an appended one (including tool bubbles, compacted
markers, markdown bodies).

### 3. Grow the window on scroll up

Use an IntersectionObserver on a sentinel element (or a rAF-throttled
scroll handler — pick one and note the choice in the commit message;
the sentinel is preferred because it fires before the user reaches the
top). Sentinel placement: a zero-height div as the first child of
`el.chatMessages`, or observe the first rendered message with a
rootMargin of ~600px.

On trigger, when `state.renderedFrom > 0`:

1. Compute the previous chunk: `state.allMessages.slice(max(0,
   renderedFrom - WINDOW), renderedFrom)`.
2. Capture `prevHeight = container.scrollHeight` and
   `prevTop = container.scrollTop`.
3. Build the chunk's nodes (via `buildMessageNode`) and insert them
   before the current first child, in order, in a single synchronous
   block (DocumentFragment is fine).
4. Restore position: `container.scrollTop = container.scrollHeight -
   prevHeight + prevTop`.
5. Update `state.renderedFrom`.

Do NOT call `scrollBottom()` during a prepend — the delta restore is
the whole point. Do NOT run the stick-to-bottom logic for prepended
messages (they are history, not live events).

When `state.renderedFrom` reaches 0, disconnect the observer / remove
the sentinel: history is exhausted.

### 4. Edges to handle

- **Streaming while scrolled up**: `appendMessage`'s existing
  stick-to-bottom logic is already correct and must stay untouched.
  The prepend path and the append path never collide because prepends
  only happen when the user is scrolled up (sentinel visible) and
  appends only re-pin when at the bottom.
- **Reconnect refetch**: `renderMessages` is called with the full list
  again. Behavior: reset the window to the latest 100 and re-pin to
  bottom (same as opening the chat). The user's scroll-up position is
  lost; this matches today's behavior and is acceptable.
- **Chat switching**: `open()` and `syncPanels()` reset
  `allMessages`/`renderedFrom` along with the existing state resets.
- **Seq dedupe**: prepended messages go through `seqTracker` like
  appended ones — verify a prepended seq that was already rendered is
  skipped (should not happen, but the guard must not corrupt the
  window bookkeeping if it does).
- **Multi-node messages**: one assistant message with N tool calls
  produces several DOM nodes. The window counts MESSAGES, not nodes —
  chunk sizes in nodes are variable; that is fine.

### 5. Module placement

`chat-messages.js` is at ~160 lines and will grow. Prefer extracting
the window logic into a new module `ralphman/static/js/chat-window.js`
following the existing factory pattern (`createChatWindowModule(deps)`
like `createChatMessagesModule`), loaded before `chat.js` in
`ralphman/static/partials/foot.html`. Keep `renderMessages`/
`appendMessage` exported from wherever the existing callers expect
them (chat.js wires them into the stream module and the open path) —
re-export or delegate so no call site breaks.

## Tests

There is no browser test harness for the chat view. Verify by:

1. Manual: open a chat with >100 messages (synthesize by sending many
   messages, or temporarily lower WINDOW to ~10 for testing and
   restore it). Confirm: the chat opens pinned to the bottom; only the
   latest window is in the DOM (inspect `#chat-messages` child count);
   scrolling up to the top of the loaded window renders the previous
   chunk with no visible jump; repeated scroll-ups keep loading until
   the oldest message; the scrollbar does not jump during prepends.
2. Manual: send a message while scrolled up — the new message appends
   at the bottom without yanking the view; scroll back down and it is
   there.
3. Manual: expand a tool bubble in an older chunk after prepending —
   expansion works and survives a chat reopen.
4. Manual: switch chats mid-scroll-up — no stale chunks from the
   previous chat appear.
5. Run the full test suite (`run_tests.py`) before completing; it must
   stay green. Note: `ralphman/tests/runs.test.js` exists — check
   whether any JS test loads chat-messages.js and update if the
   module split changes load order or exports.

## Constraints

- Client-side only: no server, API, or schema changes.
- No new dependencies; vendoring nothing.
- WINDOW = 100 messages (constant, named, easy to tune).
- No DOM trimming in this goal (explicitly out of scope).
- No new Python file may exceed 500 lines; no allowlist changes.
- Keep the `toggle` event contract and `expandedSeqs` behavior intact.
- Commit only when verified; concise commit message noting the
  sentinel-vs-scroll-handler choice.
