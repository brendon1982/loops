"use strict";

// The shared per-call actions menu for the log-style surfaces (the
// Runs view's event list, the subagents dialog's Log view, the goal
// dialog's Events tab — every surface that renders through the shared
// log-event renderer, log-renderer.js). A tool-call bubble that HAS
// type actions carries a three-dots affordance, and right-clicking
// the bubble opens the same menu at the cursor; the menu carries
// ONLY the call's type actions (Explain on run_command, View image on
// read_image with a usable path) — never a chat-only entry like
// "Branch from here". A call with no actions gets no affordance at
// all, so the native right-click stays and nothing dead renders.
//
// The chat view's per-call menu (chat-message-menu.js) is the same
// interaction bound to chat concepts (the branch flow, the chat
// state/api deps, the tool-action registry); this module is the
// chat-free primitive those views share: generic {label, run} rows,
// one positioning host, the seating and dismissal discipline. The
// renderer (log-renderer.js) owns the per-call gating and the
// affordance markup; the views construct one instance with their
// event container as the host and pass its `open` to the renderer as
// deps.openCallMenu.
//
// Plain browser script (no modules): loaded after log-image.js in
// foot.html / tests/load.js — after popover-position.js's contract
// is declared (the factory runs at page boot, past every declaration).
//
// Closure dependencies are explicit (createLogCallMenuModule(deps)):
//   host — the positioned, scrollable event container the menu is
//          appended to and measured against (the view's event list:
//          el.iterationEvents / el.goalEvents / el.subagentEvents).
//          Its CSS must be position: relative (the fallback seat's
//          ancestor); the measured seating offsets are content
//          coordinates (hostScroll) so a scrolled thread seats the
//          menu where the user sees it.
//
// open(anchor, actions) — one action row per {label, run}:
//   anchor  the dots node (a NODE: seated below-left with viewport
//           flip/shift) or a POINT {x, y} in viewport coordinates
//           (the right-click cursor: corner-seated with viewport-edge
//           flips). Re-opening the same node anchor toggles the menu
//           closed; point anchors have no identity, so every
//           right-click re-seats at the latest cursor.
//   actions the row descriptors [{label, run}]; an empty list opens
//           nothing (the menu never renders empty).
// Opening a second affordance closes the first; wire() installs the
// document-level dismissal (outside click, Escape) once.

function createLogCallMenuModule(deps) {
  const host = deps && deps.host;

  // The open menu's panel node, or null when closed. The anchor the
  // open menu is seated against (node or point), for the toggle.
  let menuPanel = null;
  let menuAnchor = null;
  // Outside dismissal is wired once: the flag keeps re-entrant wire()
  // calls from stacking listeners.
  let outsideWired = false;

  function close() {
    if (!menuPanel) return;
    const node = menuPanel;
    menuPanel = null;
    menuAnchor = null;
    if (node.parentNode) node.parentNode.removeChild(node);
  }

  // True when the anchor is a POINT {x, y} in viewport coordinates
  // (the right-click cursor) rather than a node (the dots icon).
  function isPointAnchor(anchor) {
    return !!anchor && typeof anchor.x === "number"
      && typeof anchor.y === "number";
  }

  // The toggle identity of an anchor: node anchors compare by identity
  // (re-opening the same dots closes the menu); point anchors have no
  // identity (a cursor point is always a new seat), so they never
  // match — the comparison uses a unique sentinel, not null (null is
  // also the closed menu's anchor value and would read as "already
  // open").
  const NO_TOGGLE_KEY = Symbol("point-anchor");
  function anchorKeyOf(anchor) {
    return isPointAnchor(anchor) ? NO_TOGGLE_KEY : anchor;
  }

  // One row: clicking it stops at the row (the click must not reach
  // the document-level outside-click listener), closes the menu, and
  // runs the action. A row that throws while closing has already
  // happened: the action's own error handling owns the failure.
  function buildRow(action) {
    return h("button", {
      type: "button",
      class: "log-call-menu-item",
      text: action.label,
      on: { click: (event) => {
        if (event && event.stopPropagation) event.stopPropagation();
        close();
        action.run();
      } },
    });
  }

  // Open the menu for one call's actions. Returns true when a menu is
  // open afterwards (false when the open toggled an existing one
  // closed, or the action list came up empty).
  function open(anchor, actions) {
    const already = menuAnchor === anchorKeyOf(anchor);
    close();
    if (already) return false;
    const rows = (actions || []).filter((action) => action
      && typeof action.run === "function");
    if (!rows.length || !host || !host.appendChild) return false;
    const menu = h("div", { class: "log-call-menu popover" });
    for (const action of rows) menu.appendChild(buildRow(action));
    menuPanel = menu;
    menuAnchor = anchor;
    host.appendChild(menu);
    if (anchor) {
      positionAnchoredPopover(menu, isPointAnchor(anchor) ? {
        host, anchor, side: "bottom-right", hostScroll: true,
      } : {
        host, anchor, side: "below-left", shift: true,
        hostScroll: true, gap: 4,
      });
    }
    return true;
  }

  // One document-level listener: outside clicks (anything outside the
  // open menu — menu-internal clicks stop propagation) and Escape
  // close it. Idempotent: repeated wire() calls install nothing.
  function wire() {
    if (outsideWired) return;
    outsideWired = true;
    document.addEventListener("click", (event) => {
      if (!menuPanel) return;
      if (event.target === menuPanel
          || (menuPanel.contains && menuPanel.contains(event.target))) {
        return;
      }
      close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  return { open, close, wire };
}