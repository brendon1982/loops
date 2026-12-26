"use strict";

// Chat status view-mode machinery: the header's per-status toggle
// (Do Later / Archived), the row flyout menu, the local-apply status
// logic, and the status-change promotions. Generalizes the former
// archive-only modules (chat-archive.js / chat-archive-list.js) over
// the chat status enum: "live" renders the catalogue; each non-live
// status renders its own paged listing (updated-DESC first page,
// scroll append with a bottom sentinel, debounced title search, no
// drag-reorder).
//
// createChatStatusModule(deps) constructs ONE module instance per
// non-live status (the shell builds "do_later" and "archived" once
// each); every per-status paging state, live stash and search strip
// is owned by its instance. The shell (chat.js) drives wire() on
// every instance and routes row-menu clicks through openRowMenu().
//
// Closure dependencies are explicit (board-helpers convention):
//   status   — this instance's non-live status ("do_later" /
//              "archived").
//   el       — the chat module's element map (chatList is the list
//              container; the panel is resolved from it as the
//              flyout's positioned host and append target).
//   state    — the chat module's state object, passed by reference.
//              state.viewMode is the shell's view mode ("live" or a
//              non-live status); state.chats is the view's catalogue
//              (the same reference chat-list.js renders through).
//   api      — for the status transitions and the status listing.
//   render   — the shell's renderList(): the keyed render entry
//              point both modes share.
//   onDropChat — the shell's dropLocalChat(chatId): the row leaves
//              the catalogue, and when the chat was the selected one
//              its stream closes and the panels reset.
//   onPromotedChat — the shell's promotion apply(chatId, record):
//              insert the promoted record into the live catalogue
//              (idempotent by id); the message toast is this
//              module's.
//   onDeleteChat — the shell's confirmed-delete action (the actions
//              module's remove(chatId)): the flyout's Delete option
//              runs the same confirm + API + drop path the header
//              Delete button uses.
//   schedule — the rAF seam for the scroll-append throttle.
//
// The stash half of the mode is re-exported for the shell: absorbLive
// / dropStashedLive keep the stashed live catalogue current while a
// non-live view is showing (a refresh replaces its contents in place,
// a status event drops one id) so leaving the mode never renders rows
// the server has since moved.

// The header toggles and headings, per view mode. Each instance
// paints the WHOLE header (the paint is a pure mirror of the mode),
// so the table lives at module level.
const STATUS_TOGGLE_META = {
  do_later: { elKey: "btnToggleDoLater", icon: "clock",
              heading: "Do Later" },
  archived: { elKey: "btnToggleArchive", icon: "archive-box",
              heading: "Archived chats" },
};

function createChatStatusModule(deps) {
  const { status, el, state, api, render, onDropChat, onDeleteChat,
          onPromotedChat, schedule } = deps;

  // The sidebar panel: the flyout's positioned ancestor (position:
  // relative in chat.css) and append target, and the scope the
  // outside-click check exempts.
  const panel = el.chatList.parentNode;

  // The paging/list machinery (first page on enter, scroll append,
  // sentinel row, title search) lives in chat-status-list.js; this
  // module owns the mode flip, the flyout and the promotions only.
  const list = createChatStatusListModule({
    status, viewMode: () => state.viewMode, el, state, api, render,
    onPromotedChat, schedule,
  });

  function isViewing() {
    return state.viewMode === status;
  }

  // -- header paint ----------------------------------------------------------

  // Mirror the view mode into the header: the New Chat button belongs
  // to the live list, and while a non-live view shows the header
  // cluster carries exactly ONE button — that view's toggle flipped to
  // its back state (aria-label + title + glyph), with the other toggle
  // and New Chat hidden (no cross-view navigation: the only route
  // between non-live views is back to live first). Its title-search
  // strip appears in the same step. The paint is shared, so every
  // instance runs the same mirror (idempotent).
  function paintHeader() {
    const mode = state.viewMode;
    const nonLive = mode !== "live";
    if (el.btnNewChat) setHidden(el.btnNewChat, nonLive);
    for (const key of Object.keys(STATUS_TOGGLE_META)) {
      const meta = STATUS_TOGGLE_META[key];
      const button = el[meta.elKey];
      if (!button) continue;
      const own = key === mode;
      // In a non-live view only the showing view's toggle (as the back
      // button) stays reachable; the other toggle hides until the
      // live list is showing again.
      setHidden(button, nonLive && !own);
      const label = own ? "Back to chats" : "Show " + key.replace("_", "-")
        + " chats";
      button.setAttribute("aria-label", label);
      button.setAttribute("title", label);
      button.innerHTML = icon(own ? "arrow-left" : meta.icon);
    }
    for (const key of Object.keys(STATUS_TOGGLE_META)) {
      const row = el["chat-list-search-" + key];
      if (row) setHidden(row, key !== mode);
    }
    const heading = document.getElementById("chat-list-heading");
    if (heading) {
      heading.textContent = nonLive
        ? STATUS_TOGGLE_META[mode].heading : "Chats";
    }
  }

  // -- mode flip -------------------------------------------------------------

  // Flip the view mode to this status (or back to live when this
  // status's view is already showing) and re-render the sidebar. The
  // selection is untouched: opening a non-live chat is the same open
  // path as the live list (the chat record carries its own messages).
  async function toggle() {
    closeRowMenu();
    // Every instance leaves the mode first (its own exit is a no-op
    // when it holds no stash), so at most one stash is live.
    for (const sibling of shell().statusInstances()) sibling.exitList();
    if (isViewing()) {
      state.viewMode = "live";
      render();
    } else {
      state.viewMode = status;
      await list.enter();
    }
    paintHeader();
  }

  // Leave this status's view WITHOUT flipping the shell's mode: the
  // shell's shared exit path calls this on every instance so each
  // restores its own stash. A no-op when this instance holds no
  // stash.
  function exitList() {
    if (!isViewing()) return;
    list.exit();
  }

  // The shell's live status-module registry (assigned by chat.js at
  // construction time, after all instances exist). Late binding
  // avoids a construction-order dependency between the two instances.
  let shellRef = null;
  function setShell(ref) { shellRef = ref; }
  function shell() {
    return shellRef || { statusInstances: () => [] };
  }

  // -- row flyout menu -------------------------------------------------------

  // The open flyout's panel node, or null when closed. One menu is
  // open at a time; opening a second row closes the first.
  let menuPanel = null;

  function closeRowMenu() {
    if (!menuPanel) return;
    const node = menuPanel;
    menuPanel = null;
    if (node.parentNode) node.parentNode.removeChild(node);
  }

  // One flyout option: the label, plus the click that stops the
  // bubble (the option's click must not reach the document-level
  // outside-click listener), closes the menu and runs the action.
  function menuOption(label, action) {
    return h("button", {
      type: "button",
      class: "chat-row-menu-item",
      text: label,
      on: { click: (event) => {
        if (event && event.stopPropagation) event.stopPropagation();
        closeRowMenu();
        action();
      } },
    });
  }

  // The menu follows the CURRENT view mode, not this instance's
  // status: live rows offer "Do later" + "Archive"; a row rendered
  // from the do-later view adds the restore-to-live action; an
  // archived-view row offers only Delete. Delete is always the last
  // item (destructive actions last) and routes through the shell's
  // confirmed-delete path — the same confirm + API + drop the header
  // Delete button uses.
  function buildRowMenu(chatId) {
    const menu = h("div", { class: "chat-row-menu popover" });
    if (status === "archived" && state.viewMode === "archived") {
      // The archived view carries no status actions (a chat leaves
      // the view by promotion or send); Delete is its only option.
      menu.appendChild(menuOption("Delete", () => {
        onDeleteChat(chatId);
      }));
      return menu;
    }
    if (status === "do_later" && state.viewMode === "do_later") {
      menu.appendChild(menuOption("Restore to live", () => {
        restoreToLive(chatId);
      }));
      menu.appendChild(menuOption("Archive", () => {
        archiveChat(chatId);
      }));
    } else {
      menu.appendChild(menuOption("Do later", () => {
        doLaterChat(chatId);
      }));
      menu.appendChild(menuOption("Archive", () => {
        archiveChat(chatId);
      }));
    }
    menu.appendChild(menuOption("Delete", () => {
      onDeleteChat(chatId);
    }));
    return menu;
  }

  // Open the row's flyout. Two anchor sources: a NODE (the three-dots
  // button click, or a right-click whose event carried no cursor
  // coordinates) seats the menu 4px under the anchor, flipping above
  // when that placement passes the viewport bottom; a POINT (the
  // right-click's cursor position, {x, y} in viewport coordinates)
  // puts one CORNER of the menu at the point — top-left by default,
  // the bottom edge at the point near the viewport bottom, the right
  // edge at the point near the right edge. The panel is appended to
  // the sidebar panel (position: relative) and the measured rects set
  // the offsets, with the CSS fallback seating it under the header
  // row in environments without layout (the test shim — same
  // discipline as board-action-menu.js).
  function openRowMenu(chatId, button, point) {
    const already = menuPanel && menuPanel.parentNode === button.parentNode;
    closeRowMenu();
    if (already) return;
    const menu = buildRowMenu(chatId);
    menuPanel = menu;
    let anchorRect = null;
    let panelRect = null;
    if (button && button.getBoundingClientRect
        && panel && panel.getBoundingClientRect) {
      anchorRect = button.getBoundingClientRect();
      panelRect = panel.getBoundingClientRect();
      if (anchorRect && panelRect) {
        if (point) {
          menu.style.left = (point.x - panelRect.left) + "px";
          menu.style.top = (point.y - panelRect.top) + "px";
        } else {
          menu.style.left = (anchorRect.left - panelRect.left) + "px";
          menu.style.top = (anchorRect.bottom - panelRect.top + 4) + "px";
        }
      }
    }
    panel.appendChild(menu);
    if (anchorRect && panelRect) {
      if (point) seatMenuAtPoint(menu, point, panelRect);
      else flipAboveRowMenu(menu, anchorRect, panelRect);
    }
  }

  // Viewport-bottom guard: the below placement hangs the menu's top
  // edge 4px under the anchor, so an anchor near the viewport bottom
  // would render the menu off-screen. When the menu's bottom edge
  // would pass window.innerHeight, flip it ABOVE the anchor: its
  // bottom sits 4px above the anchor's top edge. Measured after
  // append (chat-message-menu.js clampToViewport's discipline);
  // environments without a layout engine report zero rects and skip
  // the flip. The flyout lives in the sidebar (left edge), so
  // horizontal clamping is deliberately not done here.
  function flipAboveRowMenu(menu, anchorRect, panelRect) {
    if (typeof window === "undefined") return;
    if (!menu.getBoundingClientRect || !window.innerHeight) return;
    const rect = menu.getBoundingClientRect();
    if (!rect || !rect.width) return;
    if (rect.bottom <= window.innerHeight) return;
    if (!menu.style) return;
    const menuHeight = rect.height || (rect.bottom - (rect.top || 0));
    menu.style.top = (anchorRect.top - panelRect.top - menuHeight - 4) + "px";
  }

  // The point-anchored seat, right-click only. Default: the menu's
  // TOP-LEFT corner at the point. Two viewport-edge flips, each
  // seating the opposite corner at the point so the menu stays fully
  // visible: near the viewport bottom (point.y + menu height past
  // window.innerHeight) the BOTTOM edge goes at the point (opens
  // upward); near the right edge (point.x + menu width past
  // window.innerWidth) the RIGHT edge goes at the point (opens
  // leftward), clamped so the left edge never goes negative. Same
  // measure-after-append + shim-guard discipline as
  // flipAboveRowMenu: environments without a layout engine report
  // zero rects and keep the plain top-left seat.
  function seatMenuAtPoint(menu, point, panelRect) {
    if (typeof window === "undefined") return;
    if (!menu.getBoundingClientRect) return;
    if (!window.innerWidth || !window.innerHeight) return;
    const rect = menu.getBoundingClientRect();
    if (!rect || !rect.width || !menu.style) return;
    const menuHeight = rect.height || (rect.bottom - (rect.top || 0));
    const menuWidth = rect.width || (rect.right - (rect.left || 0));
    if (point.y + menuHeight > window.innerHeight) {
      menu.style.top = (point.y - menuHeight - panelRect.top) + "px";
    }
    if (point.x + menuWidth > window.innerWidth) {
      // Clamp the menu's LEFT edge at the viewport's left edge, then
      // convert back to a panel-relative offset.
      const viewportLeft = Math.max(0, point.x - menuWidth);
      menu.style.left = (viewportLeft - panelRect.left) + "px";
    }
  }

  // -- status transitions (flyout actions) ------------------------------------

  // The shared transition POST + optimistic row drop: the server's
  // status-changed event is idempotent against this local apply, and
  // the single-EventSource client may not be subscribed to the global
  // channel while a chat is open. In this status's own view the row
  // leaves that view's listing instead.
  async function transition(chatId, call) {
    try {
      await call();
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    if (isViewing()) {
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index !== -1) state.chats.splice(index, 1);
      render();
      return;
    }
    onDropChat(chatId);
  }

  function doLaterChat(chatId) {
    return transition(chatId, () => api.doLaterChat(chatId));
  }

  function archiveChat(chatId) {
    return transition(chatId, () => api.archiveChat(chatId));
  }

  // Restore one do-later chat to live (the row flyout of the Do
  // Later view): POST, then leave the do-later view with the live
  // list — the row was rendered from the do-later listing, so the
  // live catalogue (restored from the stash) never held it, and the
  // chat joins the live list on the next refresh (the accepted gap
  // for an event-only delivery, same discipline as unarchive).
  async function restoreToLive(chatId) {
    try {
      await api.undoLaterChat(chatId);
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    const index = state.chats.findIndex((c) => c.id === chatId);
    if (index !== -1) state.chats.splice(index, 1);
    state.viewMode = "live";
    list.exit();
    render();
    paintHeader();
  }

  // -- promotions (send path + status events) ----------------------------------

  // The shared promotion apply, used by BOTH delivery paths — a
  // status-changed stream event (another tab moved the chat, or a
  // send there promoted it) and the send-on-non-live-chat path (the
  // server promotes on send, but this tab must not depend on event
  // delivery while its stream is attached to the chat's own channel):
  // when the chat is the open one in a non-live view, leave the view,
  // insert the record into the live catalogue (idempotent by id), and
  // keep it selected; otherwise just drop any view row. Idempotent:
  // a duplicate apply is a no-op — and silent. The toast fires only
  // when the apply changed this tab's view (mode exited, catalogue
  // insertion, or view-row drop), so a duplicate apply — e.g. the
  // chat was already live here — adds no noise. `message` overrides
  // the toast; `record` is the chat record to insert into the live
  // catalogue when this tab does not already know the chat (the send
  // path has it from the row this tab rendered; a bare stream event
  // from another tab may not — the row then joins on the next
  // catalogue refresh, the accepted gap for an event-only delivery).
    function applyPromotion(chatId, record, message) {
    let changed = false;
    const selected = state.selected === chatId;
    if (selected && state.viewMode !== "live") {
      // Exit the view BEFORE flipping the mode: each instance's
      // exitList is keyed on it still viewing this status (only then
      // does it restore the stashed live catalogue).
      for (const sibling of shell().statusInstances()) sibling.exitList();
      state.viewMode = "live";
      render();
      changed = true;
    }
    if (state.viewMode === "live") {
      const known = state.chats.some((c) => c.id === chatId);
      if (!known) {
        onPromotedChat(chatId, record || null);
        changed = true;
      }
    } else if (isViewing()) {
      // The chat is not open here: it left this view's listing — and
      // the stash must lose it in the same step, or it reappears in
      // the live catalogue on the way back (the dropLocalChat
      // discipline: the live catalogue is stale about a chat the
      // server has moved again).
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index !== -1) {
        state.chats.splice(index, 1);
        changed = true;
      }
      onDropChat(chatId);
      render();
    }
    paintHeader();
    if (changed) toast(message || "Chat restored to the live list", "info");
  }


  // -- wiring -----------------------------------------------------------------

  function wire() {
    const meta = STATUS_TOGGLE_META[status];
    const button = el[meta.elKey];
    if (button) button.addEventListener("click", toggle);
    list.wireSearch();
    paintHeader();
  }

  // One document-level listener per instance: outside clicks
  // (anything outside the open menu — menu-internal clicks stop
  // propagation) and Escape close the flyout.
  function wireOutside() {
    document.addEventListener("click", (event) => {
      if (!menuPanel) return;
      if (event.target === menuPanel
          || (menuPanel.contains && menuPanel.contains(event.target))) return;
      closeRowMenu();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeRowMenu();
    });
  }

  return { toggle, paintHeader, openRowMenu, closeRowMenu,
           applyPromotion, wire, wireOutside, exitList, isViewing,
           setShell, absorbLive: list.absorbLive,
           dropStashedLive: list.dropStashedLive };
}
