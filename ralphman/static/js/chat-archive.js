"use strict";

// Chat view-mode machinery (archive view): the header's archive toggle,
// the row flyout menu (one action: "Archive"), and the local-apply
// archive logic — extracted from chat.js so the orchestrator stays
// under the file-size guardrail. The archive list's server-side paging,
// the infinite-scroll append and the title search live in
// chat-archive-list.js; this module delegates the mode flip to it.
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
//
// The stash half of the mode is re-exported for the shell: absorbLive /
// dropStashedLive keep the stashed live catalogue current while the
// archive view is showing (a refresh replaces its contents in place,
// an archive event drops one id) so leaving the mode never renders
// rows the server has since moved.

function createChatArchiveModule(deps) {
  const { el, state, api, render, onArchivedChat, onUnarchivedChat,
          schedule } = deps;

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
  // to its back state (aria-label + title + glyph), the heading names
  // the archive, and the title-search row appears (it belongs to the
  // archive view only).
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
    if (el.archiveSearchRow) {
      setHidden(el.archiveSearchRow, !archiveMode);
    }
    setHeading(archiveMode ? "Archived chats" : "Chats");
  }

  // -- archive list ---------------------------------------------------------

  // The paging/list machinery (first page on enter, scroll append,
  // sentinel row, title search, unarchive local apply) lives in
  // chat-archive-list.js. This module owns the mode flip only.
  const list = createChatArchiveListModule({
    el, state, api, render, onUnarchivedChat, schedule,
  });

  // Flip the view mode and re-render the sidebar. The selection is
  // untouched: opening an archived chat is the same open path as the
  // live list (the chat record carries its own messages).
  async function toggle() {
    state.archiveMode = !state.archiveMode;
    closeRowMenu();
    if (state.archiveMode) {
      await list.enter();
    } else {
      list.exit();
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

  // -- wiring -----------------------------------------------------------------

  function wire() {
    if (el.btnToggleArchive) {
      el.btnToggleArchive.addEventListener("click", toggle);
    }
    list.wireSearch();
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

  // The unarchive local apply exits archive mode when the open chat
  // is unarchived (send path / another tab), so the wrapper repaints
  // the header — paintHeader is a mode mirror and safe to call any
  // time (the row flyout path never runs it in archive mode).
  function applyUnarchive(chatId, record, message) {
    list.applyUnarchive(chatId, record, message);
    paintHeader();
  }

  return { toggle, paintHeader, openRowMenu, closeRowMenu,
           applyUnarchive, wire, wireOutside,
           absorbLive: list.absorbLive,
           dropStashedLive: list.dropStashedLive };
}
