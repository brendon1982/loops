"use strict";

// The per-message overflow menu: the "Branch from here" action, opened
// by the floating three-dots affordance (chat-messages.js) at every
// bubble's top-right corner or by right-clicking the bubble itself at
// the cursor. One menu is open at a time; opening a second affordance
// closes the first, and the menu closes on any outside click or Escape
// (chat-status.js's row-flyout discipline).
//
// Plain browser script (no modules): loaded after chat-messages.js in
// foot.html / tests/load.js; chat.js constructs it once.
//
// Closure dependencies are explicit (createChatMessageMenuModule(deps)):
//   el        — the chat module's element map; chatMessages (the
//               transcript scroll container) is the menu's positioned
//               host and append target: the shared positioning helper
//               (popover-position.js) measures the anchor against it.
//               The host is SCROLLABLE, so hostScroll keeps the offsets
//               in content coordinates on BOTH anchor kinds (the dots
//               node and the right-click cursor point).
//   state     — the chat module's state object, read by reference
//               (state.selected: the open chat the branch POST targets).
//   api       — the API client (branchChat).
//   callbacks — renderList (the keyed re-render after the new row
//               lands) and openChat (chat-actions.js open: the flow
//               that opens the branched chat).
//
// The menu is a list of option builders: buildMenu() iterates them, so
// future per-message actions drop in without touching this module's
// open/close machinery.

function createChatMessageMenuModule(deps) {
  const { el, state, api, callbacks } = deps;

  // The open menu's panel node, or null when closed. One menu is open
  // at a time; opening a second affordance closes the first.
  let menuPanel = null;
  // The anchor the open menu is seated against: a node (the dots icon,
  // measured via its rect) or a POINT {x, y} in viewport coordinates
  // (the right-click cursor). Re-opening the same anchor toggles the
  // menu closed; a point is re-seated on every open (two right-clicks
  // at different spots open the menu at the latest cursor).
  let menuAnchor = null;
  // Outside dismissal is wired once: the flag keeps re-entrant
  // wire() calls from stacking listeners.
  let outsideWired = false;

  function close() {
    if (!menuPanel) return;
    const node = menuPanel;
    menuPanel = null;
    menuAnchor = null;
    if (node.parentNode) node.parentNode.removeChild(node);
  }

  // The menu's option list: label + action per entry. Room for future
  // per-message actions lives here.
  function menuOptions(message) {
    return [
      { label: "Branch from here", action: () => branchFrom(message) },
    ];
  }

  function buildMenu(message) {
    const menu = h("div", { class: "chat-message-menu popover" });
    for (const option of menuOptions(message)) {
      // The option's click stops the bubble (it must not reach the
      // document-level outside-click listener), closes the menu and
      // runs the action.
      menu.appendChild(h("button", {
        type: "button",
        class: "chat-message-menu-item",
        text: option.label,
        on: { click: (event) => {
          if (event && event.stopPropagation) event.stopPropagation();
          close();
          option.action();
        } },
      }));
    }
    return menu;
  }

  // True when the anchor is a POINT {x, y} in viewport coordinates
  // (the right-click cursor) rather than a node (the dots icon).
  function isPointAnchor(anchor) {
    return !!anchor && typeof anchor.x === "number"
      && typeof anchor.y === "number";
  }

  // The toggle identity of an anchor: node anchors compare by identity
  // (re-opening the same dots closes the menu); point anchors have no
  // identity (a cursor point is always a new seat), so they never match
  // — the comparison uses a unique sentinel, not null (null is also the
  // closed menu's anchor value and would read as "already open").
  const NO_TOGGLE_KEY = Symbol("point-anchor");
  function anchorKeyOf(anchor) {
    return isPointAnchor(anchor) ? NO_TOGGLE_KEY : anchor;
  }

  // Open the menu for one message. A node anchor (the dots icon) seats
  // the panel below-left of the icon with viewport-safe flip/shift;
  // a point anchor (the right-click cursor) seats the panel's corner at
  // the point with viewport-edge flips (popover-position.js
  // "bottom-right"). Either way the panel is appended to the transcript
  // container (its positioning context) and the shared positioning
  // helper keeps the offsets in content coordinates — the host is
  // SCROLLABLE — and shift (node anchors only) keeps the panel inside
  // the viewport near the right edge (a user bubble's dots sit at the
  // thread's far right). The CSS fallback seating stands when no
  // layout engine measures (the test shim — the chat-row-menu
  // discipline).
  function open(anchor, message) {
    const already = menuAnchor === anchorKeyOf(anchor);
    close();
    if (already) return;
    const menu = buildMenu(message);
    menuPanel = menu;
    menuAnchor = anchor;
    el.chatMessages.appendChild(menu);
    if (anchor) {
      positionAnchoredPopover(menu, isPointAnchor(anchor) ? {
        host: el.chatMessages,
        anchor,
        side: "bottom-right",
        hostScroll: true,
      } : {
        host: el.chatMessages,
        anchor,
        side: "below-left",
        shift: true,
        hostScroll: true,
        gap: 4,
      });
    }
  }

  // The branch flow: POST the cut point (the message's seq), then open
  // the new chat. The server's chat_created event inserts the row in
  // place; renderList re-renders the list from the state the event
  // already applied, then the shared open path (chat-actions.js open)
  // fetches and shows the branched chat. A failure — an invalid cut
  // (400) or anything else — surfaces the server's message through the
  // error toast; the open chat is untouched.
  async function branchFrom(message) {
    if (!state.selected) return;
    if (message.seq === undefined) return;
    try {
      const chat = await api.branchChat(state.selected, message.seq);
      callbacks.renderList();
      await callbacks.openChat(chat.id);
    } catch (err) {
      logClientError("chat branch", err);
      toast(err.message, "error");
    }
  }

  // One document-level listener: outside clicks (anything outside the
  // open menu — menu-internal clicks stop propagation) and Escape close
  // it. Re-entrant: wire() may be called repeatedly; listeners stack.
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