"use strict";

// window-list.js — generic lazy windowed rendering for scrollable lists
// (extracted from chat-window.js).
//
// The full row set stays in memory (state.allItems), but only the most
// recent WINDOW rows are rendered initially; older chunks are rendered
// on demand as the user scrolls. The window only grows — DOM trimming
// is out of scope.
//
// Two scroll directions (deps.mode):
//   "prepend" (default) — reversed infinite scroll: the loaded window
//     ends at the OLDEST row, and scrolling up near the top prepends
//     the previous chunk (the chat transcript and Events panels).
//     Bookkeeping: state.renderedFrom = index of the oldest rendered
//     row; trigger distance prependMarginPx from the top.
//   "append" — classic infinite scroll: the newest rows render first
//     at the top, and scrolling down near the bottom appends the next
//     (older) chunk after the last rendered row (the Logs screen's
//     run list). Bookkeeping: the rendered window is
//     [state.renderedStart, state.renderedStart + state.renderedCount)
//     of the in-memory set (renderedStart only moves on a full
//     re-render); trigger distance appendMarginPx from the bottom.
//     The chunk lands one frame after the trigger, bracketed by the
//     optional onLoadStart/onLoadEnd hooks so the caller can show a
//     loading indicator while the chunk paints.
//
// The chat thread was the first consumer; the Events screen
// reuses the same logic over a static, load-once list. The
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
//               is prepended ("prepend" mode).
//   mode          — "prepend" (default) or "append"; see above.
//   appendMarginPx — ("append" mode) how close to the BOTTOM of the
//               loaded window (px) the scroll position must get before
//               the next older chunk is appended.
//   onLoadStart / onLoadEnd — ("append" mode) optional hooks fired when
//               a chunk append starts and completes (one frame apart).
//               They bracket the caller's loading indicator; without
//               them the append is fully synchronous.
//
// Trigger choice: a rAF-throttled scroll handler, NOT an
// IntersectionObserver sentinel. The fake DOM in the test harness has
// no IntersectionObserver, and a scroll handler keeps the prepend
// logic testable without a layout engine. The handler fires as soon as
// the user scrolls within prependMarginPx of the top of the loaded
// window, so the previous chunk is in place before they reach the top.

function createWindowListModule(deps) {
  const { container, state, buildItem, windowSize, prependMarginPx, itemsKey } = deps;

  // -- scroll direction ---------------------------------------------------
  // "prepend" (default): rows are newest-first-in-memory at the TOP, so
  // scrolling up near the top of the loaded window prepends the previous
  // chunk (the original reversed-infinite-scroll contract; state tracks
  // the oldest rendered row index in state.renderedFrom).
  //
  // "append": classic infinite scroll — the newest rows render first at
  // the top and scrolling down near the BOTTOM of the loaded window
  // appends the next (older) chunk after the last rendered row. The
  // rendered window is state.renderedStart .. renderedCount (see the
  // module header). The chunk lands on the frame AFTER the trigger, so
  // the caller's optional onLoadStart / onLoadEnd hooks bracket a
  // paintable loading state (the caller's "Loading older runs..."
  // indicator); the start -> append -> end order is deterministic.
  //
  // The direction picks which state bookkeeping the window reads and
  // which edge of the container arms the scroll trigger; the chunk
  // math, scroll-position preservation and listener lifecycle are
  // shared.
  const mode = deps.mode || "prepend";
  // The per-mode trigger margins are destructured up front: a plain
  // closure binding (not deps.x at the use site) keeps the hot scroll
  // path readable and the append branch self-contained.
  const appendMargin = deps.appendMarginPx;

  // The scroll listener is attached once (the container element is
  // stable across re-renders) and guarded by a rAF throttle so a scroll
  // burst runs the check at most once per frame.
  let scrollPending = false;
  // "append" mode: guards against a second trigger while a chunk load is
  // already scheduled (the two-frame start -> append sequence).
  let appendPending = false;
  // Whether the scroll listener is currently registered (attach is
  // idempotent).
  let attached = false;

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
    if (mode === "append") {
      if (appendPending) return;
      if ((state.renderedStart + state.renderedCount)
          >= allItems().length) return;
      if (container.scrollHeight - container.scrollTop - container.clientHeight
          > appendMargin) return;
      appendPending = true;
      if (deps.onLoadStart) deps.onLoadStart();
      requestAnimationFrame(() => {
        appendChunk();
        appendPending = false;
        if (deps.onLoadEnd) deps.onLoadEnd();
      });
      return;
    }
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

  // Append the next (older) chunk of rows after the last rendered row.
  // Appending grows the content BELOW the viewport, so scrollTop needs
  // no adjustment (unlike prepend); the view simply gains rows under
  // the user.
  function appendChunk() {
    // The rendered window covers [renderedStart, renderedStart +
    // renderedCount); a chunk extends the END of that range (older
    // rows). renderedStart only ever moves on a full re-render.
    const from = state.renderedStart + state.renderedCount;
    const end = Math.min(allItems().length, from + windowSize);
    const fragment = document.createDocumentFragment();
    for (let i = from; i < end; i++) {
      fragment.appendChild(buildItem(allItems()[i]));
    }
    container.appendChild(fragment);
    state.renderedCount = end - state.renderedStart;
    // History exhausted: stop listening. The listener is re-attached on
    // the next full render (attach).
    if (end >= allItems().length) detach();
  }

  // Attach the scroll listener (idempotent). Called after a full
  // windowed render. The guard matters because detach() removes the
  // listener when the window exhausts the row set, and the next
  // attach() would otherwise stack a second listener on top of any
  // still-registered one.
  function attach() {
    if (attached) return;
    attached = true;
    container.addEventListener("scroll", onScroll);
  }

  function detach() {
    if (!attached) return;
    attached = false;
    container.removeEventListener("scroll", onScroll);
  }

  return { attach, detach, prependChunk, appendChunk, maybePrepend };
}

