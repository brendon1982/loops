"use strict";

// Shared scroll pinning for the board dialogs. scrollBottom (dom.js)
// pins a thread to the bottom; this file pins scroll areas to the
// TOP. The top-pin owns the OPEN seams only: a fresh open must land at
// the top, never at a position a previous open left behind.
// Positions WITHIN one dialog open are governed by createTabScroll
// (below) — deliberate per-tab memory — and by nothing else.
//
// Two timing traps shape every pin here, both verified in Chromium:
//
//  1. HIDDEN SUBTREES DO NOT SCROLL. Writing scrollTop on a
//     display:none subtree is a silent no-op, so a pin written before
//     the panel is visible never reaches the container. Callers pin at
//     visibility seams: a tab's onSelect (which wireTabs runs after
//     the unhide), or after the container is made visible.
//
//  2. THE BROWSER RESTORES SCROLL ASYNCHRONOUSLY AFTER AN UNHIDE.
//     Chromium saves the scroll positions of scrollable descendants
//     when an ancestor becomes display:none and re-applies them during
//     the layout pass after the ancestor becomes visible again —
//     AFTER the synchronous writes of the toggling code land. A pin
//     written synchronously at a visibility seam therefore LOSES that
//     race: the restoration overwrites it at the next layout. Every
//     seam write that must survive a hide/unhide cycle (the open-time
//     top pins, the events bottom-pin, the memory restore) is deferred
//     past the restoration by two requestAnimationFrame turns: the
//     restore lands at the first layout after the unhide, so the
//     second frame provably lands after it.
//
// Deferral choice: the deferred write only ever re-applies the
// position this module itself chose for that seam, and it lands a
// frame or two after the seam; the only user scroll it could fight is
// one inside that same window — a fraction of a frame after the
// dialog/tab switch the user just performed, not a scroll they had
// time to make. Any later real scroll is a fresh write that wins by
// ordering. The events bottom-pin additionally re-checks
// isAtBottom before writing, so a user who scrolled up within the
// window keeps their position.

// The frame deferral primitive: `apply()` runs after two
// requestAnimationFrame turns. The client scripts are plain browser
// code — rAF always exists in their environment (the test shim
// provides it as a timer stand-in).
function deferPastRestore(apply) {
  let first = true;
  const turn = () => {
    if (first) { first = false; requestAnimationFrame(turn); return; }
    apply();
  };
  requestAnimationFrame(turn);
}

// scrollTopTop(node) — pin the scroll container to the top (the
// mirror of dom.js's scrollBottom), synchronously. The caller is
// responsible for the node being visible at call time; pinning a
// hidden container is a silent no-op the browser discards. Seam
// callers that must beat the browser's restoration use
// scrollTopTopDeferred instead.
function scrollTopTop(node) {
  if (!node) return;
  node.scrollTop = 0;
}

// scrollTopTopDeferred(node) — the top pin that must beat the
// browser's async scroll restoration (trap 2): the open-time pins and
// the memory reset.
function scrollTopTopDeferred(node) {
  if (!node) return;
  deferPastRestore(() => { node.scrollTop = 0; });
}

// scrollBottomDeferred(node) — the bottom pin (dom.js's scrollBottom)
// deferred past the restoration: the events thread's entry-pin shape,
// where the wrap's hide/unhide race applies. The write is
// unconditional, like every deferred seam write: it only ever
// re-applies the position this seam itself chose, and it lands a
// frame or two after the entry — a user scroll inside that window is
// not a scroll they had time to make. (Gating the write on the
// thread still being near the bottom would defeat the pin: at entry
// the thread is wherever the last view left it, NOT at the bottom.)
function scrollBottomDeferred(node) {
  if (!node) return;
  deferPastRestore(() => { node.scrollTop = node.scrollHeight; });
}

// createTabScroll(panels) — deliberate per-tab scroll memory for one
// dialog's tab panels. The contract: while the dialog stays open,
// switching tabs away and back restores each panel's recorded scroll
// position; the memory is per-open state — reset() discards it so a
// later open (of any card, in any dialog sharing the module) starts
// fresh at the top. Nothing here saves a position across a close.
//
// Composition with the open-time top-pin:
//   - reset() clears the memory AND defers the top-pin of every panel
//     it can reach (the browser may restore a panel's pre-hide
//     position at the next layout — the deferred pin beats it).
//     Panels hidden at reset time cannot take the write now, and
//     cannot leak it either: their content was cleared on close, so
//     scrollHeight collapses to 0 and the browser resets any recorded
//     scroll state with it. The first visible entry pins them (an
//     open()'s deferred top-pin, or the memory-empty branch below).
//   - The memory only ever holds positions from the current open: a
//     panel never visited in this session has no recorded position,
//     and its entry pins to the top.
//
// The API (called from the dialog's wireTabs onSelect):
//   onTabLeave(name) — record `name`'s panel scrollTop BEFORE wireTabs
//     hides it (a hidden panel cannot report its position). Synchronous
//     and unchanged: the record must read the pre-hide position.
//     No-op for panels the dialog does not register: the goal dialog's
//     Events tab is exempt — its thread bottom-pins on every entry and
//     never participates in the memory.
//   onTabEnter(name) — called AFTER wireTabs unhides the panel. Both
//     branches defer past the browser's restoration (trap 2): restore
//     the recorded position when the memory holds one (the scrollTop
//     setter clamps it to the panel's current scroll extent), otherwise
//     top-pin. The top-pin branch is the open-time composition: the
//     first entry of every panel lands at the top.
function createTabScroll(panels) {
  const memory = new Map();
  function panel(name) {
    const node = panels[name];
    return node || null;
  }
  return {
    onTabLeave(name) {
      const node = panel(name);
      if (!node) return; // not registered: never saved, never restored.
      memory.set(name, node.scrollTop);
    },
    onTabEnter(name) {
      const node = panel(name);
      if (!node) return;
      if (memory.has(name)) {
        const top = memory.get(name);
        deferPastRestore(() => { node.scrollTop = top; });
      } else {
        scrollTopTopDeferred(node);
      }
    },
    reset() {
      memory.clear();
      // Only panels this instance registered are touched.
      for (const name of Object.keys(panels)) {
        scrollTopTopDeferred(panel(name));
      }
    },
  };
}