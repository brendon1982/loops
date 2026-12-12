"use strict";

// window-list.js — generic lazy windowed rendering for scrollable lists
// (extracted from chat-window.js, goal 87).
//
// The full row set stays in memory (state.allItems), but only the most
// recent WINDOW rows are rendered initially; older chunks are rendered
// on demand as the user scrolls up ("reversed infinite scroll"). The
// window only grows — DOM trimming is out of scope.
//
// The chat thread (goal 67) was the first consumer; the Events screen
// (goal 87) reuses the same logic over a static, load-once list. The
// chat-specific pieces (the CHAT_WINDOW_SIZE / CHAT_PREPEND_MARGIN_PX
// constants, the chatMessages element, the message node builder) are
// injected by the caller, so this module stays generic.
//
// Plain browser script (no modules): loaded before chat-window.js and
// events-view.js in foot.html / tests/load.js, so its top-level factory
// declaration is visible to them in the shared scope.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   container — the scroll container the rows are appended to.
//   state     — the caller's state object, passed by reference.
//               state.itemsKey names the state property holding the
//               full row set (oldest first) — the chat passes
//               "allMessages", the Events screen passes "allItems".
//               state.renderedFrom is the index of the oldest
//               currently-rendered row (0 = everything rendered).
//   buildItem(item) — the caller's node builder, so prepended rows
//               render identically to appended ones.
//   windowSize — rows covered by the initial render and each prepend
//               chunk (the chat passes CHAT_WINDOW_SIZE).
//   prependMarginPx — how close to the top of the loaded window (px)
//               the scroll position must get before the previous chunk
//               is prepended.
//
// Trigger choice: a rAF-throttled scroll handler, NOT an
// IntersectionObserver sentinel. The fake DOM in the test harness has
// no IntersectionObserver, and a scroll handler keeps the prepend
// logic testable without a layout engine. The handler fires as soon as
// the user scrolls within prependMarginPx of the top of the loaded
// window, so the previous chunk is in place before they reach the top.

function createWindowListModule(deps) {
  const { container, state, buildItem, windowSize, prependMarginPx, itemsKey } = deps;

  // The scroll listener is attached once (the container element is
  // stable across re-renders) and guarded by a rAF throttle so a scroll
  // burst runs the check at most once per frame.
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
  // of the loaded window and older rows remain.
  function maybePrepend() {
    if (state.renderedFrom <= 0) return;
    if (container.scrollTop > prependMarginPx) return;
    prependChunk();
  }

  // The full row set lives under the caller-named state property
  // (itemsKey), so the chat's state.allMessages and the Events screen's
  // state.allItems both satisfy the same contract.
  function allItems() {
    return state[itemsKey] || [];
  }

  // Prepend the previous chunk of rows, preserving the scroll position:
  // the content above the viewport grows by (newHeight - prevHeight), so
  // scrollTop must grow by the same delta or the view would jump.
  // Prepended rows are history, not live events, so no stick-to-bottom
  // logic applies.
  function prependChunk() {
    const from = state.renderedFrom;
    const start = Math.max(0, from - windowSize);
    const chunk = allItems().slice(start, from);
    const prevHeight = container.scrollHeight;
    const prevTop = container.scrollTop;
    // Insert before the first rendered row (the first child — the
    // scroll-handler trigger has no sentinel element); fall back to
    // append if the container is somehow empty.
    const firstChild = container.children[0] || null;
    const fragment = document.createDocumentFragment();
    for (const item of chunk) {
      fragment.appendChild(buildItem(item));
    }
    container.insertBefore(fragment, firstChild);
    container.scrollTop = container.scrollHeight - prevHeight + prevTop;
    state.renderedFrom = start;
    // History exhausted: stop listening. The listener is re-attached on
    // the next full render (attach).
    if (start === 0) detach();
  }

  // Attach the scroll listener (idempotent). Called after a full
  // windowed render.
  function attach() {
    container.addEventListener("scroll", onScroll);
  }

  function detach() {
    container.removeEventListener("scroll", onScroll);
  }

  return { attach, detach, prependChunk, maybePrepend };
}
