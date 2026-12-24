"use strict";

// The per-message overflow menu: the "Branch from here" action on the
// floating three-dots affordance (chat-messages.js) at every bubble's
// top-right corner. One menu is open at a time; opening a second
// affordance closes the first, and the menu closes on any outside
// click or Escape (chat-status.js's row-flyout discipline).
//
// Plain browser script (no modules): loaded after chat-messages.js in
// foot.html / tests/load.js; chat.js constructs it once.
//
// Closure dependencies are explicit (createChatMessageMenuModule(deps)):
//   el        — the chat module's element map; chatMessages (the
//               transcript scroll container) is the menu's positioned
//               host and append target (.chat-messages is the bubble
//               wrapper's positioning context, so measured offsets from
//               the dots icon place the panel directly under the icon).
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
  // The dots trigger the open menu is anchored to (its rect sets the
  // measured offsets).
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

  // Open the menu for one message, anchored under its dots icon: the
  // panel is appended to the transcript container (its positioning
  // context) and the icon's measured rect sets the offsets, with the
  // CSS fallback seating it near the container's top-right when no
  // layout engine measures (the test shim — the chat-row-menu
  // discipline).
  function open(anchor, message) {
    const already = menuAnchor === anchor;
    close();
    if (already) return;
    const menu = buildMenu(message);
    menuPanel = menu;
    menuAnchor = anchor;
    if (anchor && anchor.getBoundingClientRect
        && el.chatMessages.getBoundingClientRect) {
      const anchorRect = anchor.getBoundingClientRect();
      const hostRect = el.chatMessages.getBoundingClientRect();
      if (anchorRect && hostRect) {
        // The panel is absolutely positioned inside the SCROLLABLE
        // container, so its offsets live in content coordinates: add
        // the container's scroll offsets or a scrolled transcript
        // seats the menu above the visible area (invisible click).
        const scrollLeft = el.chatMessages.scrollLeft || 0;
        const scrollTop = el.chatMessages.scrollTop || 0;
        menu.style.left = (anchorRect.left - hostRect.left + scrollLeft) + "px";
        menu.style.top = (anchorRect.bottom - hostRect.top + scrollTop + 4) + "px";
      }
    }
    el.chatMessages.appendChild(menu);
    clampToViewport(menu);
  }

  // Right-edge guard: an anchor near the viewport's right edge (a
  // user bubble's dots sit at the thread's far right) would push the
  // panel off-screen, so shift it left until its right edge fits.
  // Measured after append; environments without a layout engine report
  // zero rects and skip the clamp.
  function clampToViewport(menu) {
    if (!menu.getBoundingClientRect || typeof window === "undefined") {
      return;
    }
    const rect = menu.getBoundingClientRect();
    if (!rect || !rect.width) return;
    const overflow = rect.right - (window.innerWidth || 0) + 8;
    if (overflow > 0 && menu.style) {
      const current = parseFloat(menu.style.left) || 0;
      menu.style.left = Math.max(0, current - overflow) + "px";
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