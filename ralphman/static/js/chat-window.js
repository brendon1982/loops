"use strict";

// Lazy windowed rendering for the chat thread (goal 67): the full
// transcript stays in memory (state.allMessages), but only the most
// recent WINDOW messages are rendered initially; older chunks are
// rendered on demand as the user scrolls up ("reversed infinite
// scroll"). The window only grows — DOM trimming is out of scope.
//
// The generic scroll-up prepend logic lives in window-list.js (goal 87
// extraction); this file is the chat's thin adapter: it binds the chat
// element map, state and message node builder to the shared factory and
// keeps the chat-specific constants.
//
// Plain browser script (no modules): loaded after window-list.js and
// before chat-messages.js in foot.html / tests/load.js, so its
// top-level factory declaration is visible to chat-messages.js in the
// shared scope.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   el        — the chat module's element map (chatMessages is the
//               scroll container the messages are appended to).
//   state     — the chat module's state object, passed by reference.
//               state.allMessages is the full transcript (set by
//               renderMessages); state.renderedFrom is the index of the
//               oldest currently-rendered message (0 = everything
//               rendered). Both are reset by syncPanels/open in chat.js.
//   buildMessageNode(message) — the node builder from chat-messages.js,
//               passed in so prepended messages render identically to
//               appended ones (tool bubbles, compacted markers,
//               markdown bodies).

// How many messages the initial render (and each prepend chunk) covers.
const CHAT_WINDOW_SIZE = 100;

// How close to the top of the loaded window (px) the scroll position
// must get before the previous chunk is prepended.
const CHAT_PREPEND_MARGIN_PX = 600;

function createChatWindowModule(deps) {
  const { el, state, buildMessageNode } = deps;

  // The shared windowing logic (window-list.js) over the chat's
  // container, state and message builder. The chat state carries the
  // full transcript in state.allMessages and the window bookkeeping in
  // state.renderedFrom — the exact contract window-list.js expects.
  const windowList = createWindowListModule({
    container: el.chatMessages,
    state,
    buildItem: buildMessageNode,
    windowSize: CHAT_WINDOW_SIZE,
    prependMarginPx: CHAT_PREPEND_MARGIN_PX,
    itemsKey: "allMessages",
  });

  return windowList;
}
