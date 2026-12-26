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
// a status event drops one id, a promotion inserts one) so leaving the
// mode never renders rows the server has since moved.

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

  // Open the row's flyout. The positioning discipline lives in the
  // shared popover-position.js helper: the caller appends the menu to
  // the panel (position: relative) and then hands the helper the host,
  // the anchor (a NODE — the three-dots button, or a right-click whose
  // event carried no cursor coordinates — or a POINT {x, y} in viewport
  // coordinates), and the preferred side ("below" for the node anchor,
  // "bottom-right" for the point anchor: the menu's top-left corner at
  // the point by default). The helper measures AFTER the append (the
  // shim-guard discipline) and flips/clamps so the menu stays fully
  // inside the viewport; environments without a layout engine report
  // zero rects and the CSS fallback seating stands (same discipline as
  // board-action-menu.js).
  function openRowMenu(chatId, button, point) {
    const already = menuPanel && menuPanel.parentNode === button.parentNode;
    closeRowMenu();
    if (already) return;
    const menu = buildRowMenu(chatId);
    menuPanel = menu;
    panel.appendChild(menu);
    positionAnchoredPopover(menu, {
      host: panel,
      anchor: point ? { x: point.x, y: point.y } : button,
      side: point ? "bottom-right" : "below",
      gap: 4,
    });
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
  // list. This tab has the row it clicked (this view's catalogue
  // entry), so it inserts the record into the live catalogue in
  // place — the chat shows immediately, no refetch (the server's
  // chat_undolater event, carrying the same trio, applies silently
  // on top).
  async function restoreToLive(chatId) {
    const row = state.chats.find((c) => c.id === chatId);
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
    // The view exited, so state.chats IS the restored live stash:
    // the insert lands the chat in the live catalogue in place. With
    // no row rendered here (paging lag) the mode flip stands alone
    // and the chat joins on the next refresh.
    if (row) {
      onPromotedChat(chatId, { id: row.id, title: row.title,
                               position: row.position });
    }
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
  // catalogue when this tab does not already know the chat: every
  // delivery path carries the row (the send path from the row this
  // tab rendered; the status events from the published
  // id/title/position trio), so the insert needs no refetch.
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
      // The chat is not open here: it left this view's listing.
      // The stash must reconcile in the same step: a promotion
      // carrying the record lands the row in the stashed live
      // catalogue so it is there on the way back; a bare id-only
      // apply keeps the drop discipline (the live catalogue must not
      // carry a chat the server has moved again — the dropLocalChat
      // discipline).
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index !== -1) {
        state.chats.splice(index, 1);
        changed = true;
      }
      if (record) {
        list.insertStashedLive(record);
      } else {
        onDropChat(chatId);
      }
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
