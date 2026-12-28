"use strict";

// Shared scroll pinning for the board dialogs. scrollBottom (dom.js)
// pins a thread to the bottom; this file pins scroll areas to the
// TOP. The top-pin owns the OPEN seams only: a fresh open must land at
// the top, never at a position a previous open left behind.
// Positions WITHIN one dialog open are governed by createTabScroll
// (below) — deliberate per-tab memory — and by nothing else.
//
// The timing trap is the same one the goal dialog's events
// bottom-pin documents: writing scrollTop on a display:none subtree
// is a silent no-op, so a pin written before the panel is visible
// never reaches the container. Every caller pins at visibility seams
// (a tab's onSelect, which wireTabs runs after the unhide; or after
// the container is made visible).

// scrollTopTop(node) — pin the scroll container to the top (the
// mirror of dom.js's scrollBottom). The caller is responsible for the
// node being visible at call time; pinning a hidden container is a
// silent no-op the browser discards.
function scrollTopTop(node) {
  if (!node) return;
  node.scrollTop = 0;
}

// createTabScroll(panels) — deliberate per-tab scroll memory for one
// dialog's tab panels. The contract: while the dialog stays open,
// switching tabs away and back restores each panel's recorded scroll
// position; the memory is per-open state — reset() discards it so a
// later open (of any card, in any dialog sharing the module) starts
// fresh at the top. Nothing here saves a position across a close.
//
// Composition with the open-time top-pin:
//   - reset() clears the memory AND pins every panel it can. The
//     visible panels take the pin directly; panels currently hidden
//     (display:none) cannot take it — the write is a silent no-op —
//     but they cannot leak it either: their content was cleared on
//     close, so scrollHeight collapses to 0 and a browser resets any
//     recorded scroll state with it. The first visible entry pins them
//     (an open() top-pin, or the memory-empty top-pin branch below).
//   - The memory only ever holds positions from the current open: a
//     panel never visited in this session has no recorded position,
//     and its entry pins to the top.
//
// The API (called from the dialog's wireTabs onSelect):
//   onTabLeave(name) — record `name`'s panel scrollTop BEFORE wireTabs
//     hides it (a hidden panel cannot report its position). No-op for
//     panels the dialog does not register: the goal dialog's Events
//     tab is exempt — its thread bottom-pins on every entry and never
//     participates in the memory.
//   onTabEnter(name) — called AFTER wireTabs unhides the panel:
//     restore the recorded position when the memory holds one (the
//     scrollTop setter clamps it to the panel's current scroll
//     extent), otherwise top-pin. The top-pin branch is the open-time
//     composition: the first entry of every panel lands at the top.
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
        node.scrollTop = memory.get(name); // clamped to the extent.
      } else {
        scrollTopTop(node);
      }
    },
    reset() {
      memory.clear();
      // Only panels this instance registered are touched.
      for (const name of Object.keys(panels)) scrollTopTop(panel(name));
    },
  };
}
