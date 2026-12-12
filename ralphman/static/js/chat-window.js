"use strict";

// Lazy windowed rendering for the chat thread (goal 67): the full
// transcript stays in memory (state.allMessages), but only the most
// recent WINDOW messages are rendered initially; older chunks are
// rendered on demand as the user scrolls up ("reversed infinite
// scroll"). The window only grows — DOM trimming is out of scope.
//
// Plain browser script (no modules): loaded before chat-messages.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to chat-messages.js in the shared scope.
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
//
// Trigger choice: a rAF-throttled scroll handler, NOT an
// IntersectionObserver sentinel. The fake DOM in the test harness has
// no IntersectionObserver, and a scroll handler keeps the prepend
// logic testable without a layout engine. The handler fires as soon as
// the user scrolls within PREPEND_MARGIN_PX of the top of the loaded
// window, so the previous chunk is in place before they reach the top.
//
// isAtBottom/scrollBottom live in dom.js (loaded before this file).

// How many messages the initial render (and each prepend chunk) covers.
const CHAT_WINDOW_SIZE = 100;

// How close to the top of the loaded window (px) the scroll position
// must get before the previous chunk is prepended.
const CHAT_PREPEND_MARGIN_PX = 600;

function createChatWindowModule(deps) {
  const { el, state, buildMessageNode } = deps;

  // The scroll listener is attached once (the container element is
  // stable across chat switches) and guarded by a rAF throttle so a
  // scroll burst runs the check at most once per frame.
  let scrollPending = false;

  function onScroll() {
    if (scrollPending) return;
    scrollPending = true;
    requestAnimationFrame(() => {
      scrollPending = false;
      maybePrepend();
    });
  }

  // Prepend the previous chunk when the user has scrolled near the top
  // of the loaded window and older messages remain.
  function maybePrepend() {
    if (state.renderedFrom <= 0) return;
    const container = el.chatMessages;
    if (container.scrollTop > CHAT_PREPEND_MARGIN_PX) return;
    prependChunk();
  }

  // Prepend the previous chunk of messages, preserving the scroll
  // position: the content above the viewport grows by (newHeight -
  // prevHeight), so scrollTop must grow by the same delta or the view
  // would jump. Never calls scrollBottom — the delta restore is the
  // whole point. Prepended messages are history, not live events, so
  // the stick-to-bottom logic does not apply.
  function prependChunk() {
    const container = el.chatMessages;
    const from = state.renderedFrom;
    const start = Math.max(0, from - CHAT_WINDOW_SIZE);
    const chunk = state.allMessages.slice(start, from);
    const prevHeight = container.scrollHeight;
    const prevTop = container.scrollTop;
    // Insert before the first rendered message (the first child — the
    // scroll-handler trigger has no sentinel element); fall back to
    // append if the container is somehow empty.
    const firstChild = container.children[0] || null;
    const fragment = document.createDocumentFragment();
    for (const message of chunk) {
      fragment.appendChild(buildMessageNode(message));
    }
    container.insertBefore(fragment, firstChild);
    container.scrollTop = container.scrollHeight - prevHeight + prevTop;
    state.renderedFrom = start;
    // History exhausted: stop listening. The listener is re-attached on
    // the next full render (renderMessages).
    if (start === 0) detach();
  }

  // Attach the scroll listener (idempotent). Called by renderMessages
  // after a full windowed render.
  function attach() {
    el.chatMessages.addEventListener("scroll", onScroll);
  }

  function detach() {
    el.chatMessages.removeEventListener("scroll", onScroll);
  }

  return { attach, detach, prependChunk, maybePrepend };
}
