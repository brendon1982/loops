"use strict";

// Chat view-mode machinery (archive view): the header's archive toggle,
// the archive-mode list fetch/render, the row flyout menu (one action:
// "Archive"), and the local-apply archive/unarchive logic — extracted
// from chat.js so the orchestrator stays under the file-size guardrail.
// Factory style (like the other chat group modules):
// createChatArchiveModule(deps) returns the module's functions; chat.js
// constructs it once, drives toggle()/wire()/wireOutside() from its own
// wire(), and routes the row-menu clicks through openRowMenu().
//
// Closure dependencies are explicit (board-helpers convention):
//   state  — the chat module's state object, passed by reference.
//            state.archiveMode is this module's view-mode flag;
//            state.chats is the archive view's catalogue (the same
//            reference chat-list.js renders through).
//   el     — the chat module's element map (chatList is the list
//            container; the panel is resolved from it as the flyout's
//            positioned host and append target).
//   api    — for archiveChat / unarchiveChat / listArchivedChats.
//   render — the chat module's renderList(): the keyed render entry
//            point both modes share.
//   onArchivedChat — the shell's dropLocalChat(chatId): the row leaves
//            the catalogue, and when the chat was the selected one its
//            stream closes and the panels reset.
//   onUnarchivedChat — the shell's unarchive-apply(chatId, record):
//            the local-apply path (server event or send-on-archived):
//            exit archive mode when the chat is open, insert the record
//            into the live catalogue, keep the selection.

function createChatArchiveModule(deps) {
  const { el, state, api, render, onArchivedChat, onUnarchivedChat } = deps;

  // The sidebar panel: the flyout's positioned ancestor (position:
  // relative in chat.css) and append target, and the scope the
  // outside-click check exempts.
  const panel = el.chatList.parentNode;

  // -- header toggle --------------------------------------------------------

  function setHeading(text) {
    const heading = document.getElementById("chat-list-heading");
    if (heading) heading.textContent = text;
  }

  // Mirror the view mode into the header: the New Chat button and the
  // heading belong to the live list; in archive mode the toggle flips
  // to its back state (aria-label + title + glyph) and the heading
  // names the archive.
  function paintHeader() {
    const archiveMode = Boolean(state.archiveMode);
    if (el.btnNewChat) setHidden(el.btnNewChat, archiveMode);
    if (el.btnToggleArchive) {
      const label = archiveMode ? "Back to chats" : "Show archived chats";
      el.btnToggleArchive.setAttribute("aria-label", label);
      el.btnToggleArchive.setAttribute("title", label);
      el.btnToggleArchive.innerHTML = icon(archiveMode
        ? "arrow-left" : "archive-box");
    }
    setHeading(archiveMode ? "Archived chats" : "Chats");
  }

  // -- archive list ---------------------------------------------------------

  // The live catalogue's array reference, stashed while archive mode is
  // on. The archive fetch REPLACES state.chats (the shared field the
  // list renders through); toggling back must restore the live list
  // first, or the archive rows would render under "Chats". A
  // refresh() during archive mode reassigns state.chats to a fresh
  // live array this module never sees, leaving the stash one refresh
  // stale — the same accepted gap as refresh rendering live records
  // under the archive heading while the mode is on.
  let liveChats = null;

  // Leave archive mode: restore the live catalogue and repaint the
  // header. Callers re-render as needed.
  function exitArchiveMode() {
    state.archiveMode = false;
    if (liveChats !== null) {
      state.chats = liveChats;
      liveChats = null;
    }
    paintHeader();
  }

  // One page of archived chats (no infinite scroll yet — a later goal
  // adds paging): the records land in state.chats and the shared keyed
  // render draws them (chat-list.js renders rows without the flyout and
  // without drag in archive mode).
  async function loadArchive() {
    try {
      const data = await api.listArchivedChats({});
      state.chats = data.chats || [];
    } catch (err) {
      state.chats = [];
      toast(err.message, "error");
    }
    render();
  }

  // Flip the view mode and re-render the sidebar. The selection is
  // untouched: opening an archived chat is the same open path as the
  // live list (the chat record carries its own messages).
  async function toggle() {
    state.archiveMode = !state.archiveMode;
    closeRowMenu();
    if (state.archiveMode) {
      if (liveChats === null) liveChats = state.chats;
      await loadArchive();
    } else {
      exitArchiveMode();
      render();
    }
    paintHeader();
  }

  // -- row flyout menu -------------------------------------------------------

  // The open flyout's panel node, or null when closed. One menu is open
  // at a time; opening a second row closes the first.
  let menuPanel = null;

  function closeRowMenu() {
    if (!menuPanel) return;
    const node = menuPanel;
    menuPanel = null;
    if (node.parentNode) node.parentNode.removeChild(node);
  }

  function buildRowMenu(chatId) {
    const menu = h("div", { class: "chat-row-menu popover" });
    const option = h("button", {
      type: "button",
      class: "chat-row-menu-item",
      text: "Archive",
      on: { click: (event) => {
        // Stop first: the click must not bubble to the outside-click
        // listener on its way out (its own panel-stopPropagation only
        // covers clicks bubbling THROUGH the panel node itself, not
        // the option's handlers firing on the way down's bubble).
        if (event && event.stopPropagation) event.stopPropagation();
        closeRowMenu();
        archiveChat(chatId);
      } },
    });
    menu.appendChild(option);
    return menu;
  }

  // Open the row's flyout, anchored to its three-dots button: the panel
  // is appended to the sidebar panel (position: relative) and the
  // button's measured rect sets the offsets, with the CSS fallback
  // seating it under the header row in environments without layout
  // (the test shim — same discipline as board-action-menu.js).
  function openRowMenu(chatId, button) {
    const already = menuPanel && menuPanel.parentNode === button.parentNode;
    closeRowMenu();
    if (already) return;
    const menu = buildRowMenu(chatId);
    menuPanel = menu;
    if (button && button.getBoundingClientRect
        && panel && panel.getBoundingClientRect) {
      const buttonRect = button.getBoundingClientRect();
      const panelRect = panel.getBoundingClientRect();
      if (buttonRect && panelRect) {
        menu.style.left = (buttonRect.left - panelRect.left) + "px";
        menu.style.top = (buttonRect.bottom - panelRect.top + 4) + "px";
      }
    }
    panel.appendChild(menu);
  }

  // -- archive / unarchive local applies --------------------------------------

  // Archive one chat: POST, then the optimistic in-place drop (same
  // discipline as the delete path — the server's `chat_archived` event
  // is idempotent against this local apply, and the single-EventSource
  // client may not be subscribed to the global channel while a chat is
  // open). In archive mode the row leaves the archive view instead.
  async function archiveChat(chatId) {
    try {
      await api.archiveChat(chatId);
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    if (state.archiveMode) {
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index !== -1) state.chats.splice(index, 1);
      render();
      return;
    }
    onArchivedChat(chatId);
  }

  // The shared unarchive apply, used by BOTH delivery paths — the
  // `chat_unarchived` stream event (another tab unarchived) and the
  // send-on-archived-chat path (the server unarchives on send, but this
  // tab must not depend on event delivery while its stream is attached
  // to the chat's own channel): when the chat is the open one, leave
  // archive mode, insert the record into the live catalogue (idempotent
  // by id), and keep it selected; otherwise just drop any archive-view
  // row. Idempotent: a duplicate apply is a no-op beyond the re-render.
  // `message` overrides the toast (the send path names the send);
  // `record` is the chat record to insert into the live catalogue when
  // this tab does not already know the chat (the send path has it from
  // the server's unarchive-on-send response; a bare stream event from
  // another tab may not — the row then joins on the next catalogue
  // refresh, the accepted gap for an event-only delivery).
  function applyUnarchive(chatId, record, message) {
    const selected = state.selected === chatId;
    if (selected && state.archiveMode) {
      exitArchiveMode();
      render();
    }
    if (!state.archiveMode) {
      const known = state.chats.some((c) => c.id === chatId);
      if (!known) {
        onUnarchivedChat(chatId, record || null);
      }
    } else {
      // The chat is not open here: drop its row from the archive view.
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index !== -1) state.chats.splice(index, 1);
      render();
    }
    toast(message || "Chat unarchived", "info");
  }

  // -- wiring -----------------------------------------------------------------

  function wire() {
    if (el.btnToggleArchive) {
      el.btnToggleArchive.addEventListener("click", toggle);
    }
    paintHeader();
  }

  // One document-level listener: outside clicks (anything outside the
  // open menu — menu-internal clicks stop propagation) and Escape close
  // the flyout.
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
           applyUnarchive, wire, wireOutside };
}