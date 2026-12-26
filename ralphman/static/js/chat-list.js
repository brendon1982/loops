"use strict";

// Chat sidebar list + drag-and-drop reorder: the list rendering, the
// per-item builders, the DnD handlers and the reorder API call,
// extracted from chat.js. Factory style (like the other view
// modules): createChatListModule(deps) returns the module's functions;
// chat.js constructs it once and calls into it.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   el        — the chat module's element map (chatList is the drop
//               target and the keyed list container).
//   state     — the chat module's state object, passed by reference.
//               state.chats is the catalogue; state.dragging is the
//               in-flight drag record ({ id } while a drag is live)
//               and state.selected drives the item highlight.
//               The fields are NOT duplicated here.
//   api       — for reorderChat (api.reorderChat).
//   refresh   — the chat module's refresh(): called on reorder failure
//               so the list snaps back to the server's order. The
//               reorder-failure notice surfaces as a toast (toast.js).
//   open — the chat module's item action: the item button opens the
//               chat, reading the id from the node's dataset so a
//               reused item keeps working across keyed re-renders.
//   openRowMenu — the flyout trigger: opens the row's status menu,
//               anchored to the node passed as second argument (the
//               three-dots button or, on right-click, the row),
//               optionally at the {x, y} cursor point passed as third
//               argument (right-click only; absent = node anchor).
//   renderList — the chat module's own re-render callback (refresh,
//               open, reorder): called after a reorder so the list
//               reconciles. Watch out: chat.js's local renderList
//               shadows the global keyed renderList from dom.js; the
//               keyed call goes through the domRenderList alias
//               captured at the top of this file.
//
// sortChats, dropPosition and setItemTitle live in chat-helpers.js;
// h, renderEmptyItem and the keyed renderList live in dom.js;
// formatDate lives in format.js (all loaded before this file).
//
// View mode: state.viewMode (owned by chat-status.js, same shared
// state object) switches the sidebar between the live catalogue and a
// non-live status's listing. In a non-live view the rows are NOT
// draggable (no drag-reorder) — the DnD handlers no-op — while every
// view keeps the flyout triggers: the three-dots button and a
// right-click on the row (the menu's options follow the view mode).
// The status lists themselves are fetched by chat-status.js and
// rendered through the same keyed path.

// dom.js's keyed renderList, captured at top level: the `renderList`
// dep (chat.js's sidebar-list entry point) shadows the global inside
// createChatListModule, so the keyed call goes through this alias.
const domRenderList = renderList;

// The empty-state wording per view mode (the "New Chat" hint belongs
// to live mode only — New Chat is hidden in the non-live views).
const EMPTY_TEXT_BY_MODE = {
  live: "No chats yet. Click 'New Chat' to start one.",
  do_later: "No do-later chats.",
  archived: "No archived chats.",
};

function createChatListModule(deps) {
  const { el, state, api, refresh, renderList, open, openRowMenu } = deps;

  // The flyout's icon markup: a VERTICAL three-dots glyph (ellipsis
  // stands for three), built once as a trusted constant string and
  // shared by every row's three-dots button.
  const rowMenuIcon = icon("ellipsis-vertical");

  // -- drag and drop -------------------------------------------------------
  // Native HTML5 DnD, mirroring board.js's patterns: draggable items,
  // a module-level in-flight drag record, preventDefault on dragover,
  // and the reorder API fired exactly once on drop (never mid-drag).

  // sortChats lives in chat-helpers.js (loaded before this file).

  // A non-live view has no reorder: every drag handler no-ops (the
  // rows are also rendered non-draggable, but the guards keep a stray
  // dragstart from opening a drag record).
  function inStatusView() {
    return state.viewMode !== "live";
  }

  function onChatDragStart(event, chatId) {
    if (inStatusView()) return;
    state.dragging = { id: chatId };
    if (event.dataTransfer) {
      try {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", chatId);
      } catch (err) { /* older test doubles may lack setData */ }
    }
  }

  function onChatDragEnd() {
    state.dragging = null;
    clearDropIndicator();
  }

  // The <li> the pointer is over, or null when the pointer is not over
  // a real chat item (gaps, the empty-state row).
  function chatItemFromEvent(event) {
    let node = event.target;
    while (node && node !== el.chatList) {
      if (node.dataset && node.dataset.chatId) return node;
      node = node.parentNode;
    }
    return null;
  }

  function onChatDragOver(event) {
    if (inStatusView() || !state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    if (event.dataTransfer) {
      try { event.dataTransfer.dropEffect = "move"; } catch (err) { /* ignore */ }
    }
    const li = chatItemFromEvent(event);
    clearDropIndicator();
    if (!li || li.dataset.chatId === state.dragging.id) return;
    // Indicator on the hovered slot: above the item when the pointer is
    // in its upper half, below otherwise.
    // The harness's fake elements have no layout: getBoundingClientRect
    // is absent there, so fall back to the pointer position alone (the
    // browser always has a real rect).
    const rect = li.getBoundingClientRect ? li.getBoundingClientRect() : null;
    const y = event.clientY !== undefined ? event.clientY : 0;
    const above = rect
      ? y < rect.top + rect.height / 2
      : y < 12;
    li.classList.add(above ? "chat-drop-above" : "chat-drop-below");
  }

  function onChatDragLeave(event) {
    const li = chatItemFromEvent(event);
    if (li) li.classList.remove("chat-drop-above", "chat-drop-below");
  }

  function clearDropIndicator() {
    for (const li of Array.from(el.chatList.children)) {
      li.classList.remove("chat-drop-above", "chat-drop-below");
    }
  }

  // dropPosition lives in chat-helpers.js (loaded before this file).

  function onChatDrop(event) {
    if (inStatusView() || !state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    const drag = state.dragging;
    const li = chatItemFromEvent(event);
    const below = Boolean(li)
      && li.classList.contains("chat-drop-below");
    state.dragging = null;
    clearDropIndicator();
    const position = dropPosition(state.chats, drag.id,
      li ? li.dataset.chatId : null, below);
    if (position === null) return; // same slot: no API call
    reorderChat(drag.id, position);
  }

  // Fire the reorder exactly once (on drop). On success the dragging tab
  // applies the new position optimistically: the `chat_reordered`
  // event is published on the global "chats" channel, which the
  // single-EventSource client is not subscribed to while the stream is
  // attached to a chat or a board channel, so the local update must not
  // depend on event delivery. Applying the same position twice is
  // idempotent — the `chat_reordered` handler and this update both just set
  // `chat.position` and re-sort. On failure the error is shown and a refresh
  // snaps the list back to the server's order (board.js's moveFeature
  // discipline).
  async function reorderChat(chatId, position) {
    try {
      await api.reorderChat(chatId, position);
      const chat = state.chats.find((c) => c.id === chatId);
      if (chat) {
        chat.position = position;
        sortChats(state.chats);
        renderList();
      }
    } catch (err) {
      await refresh();
      toast(err.message, "error");
    }
  }

  // Keyed rendering (dom.js renderList): the list is reconciled by chat
  // id, so a re-render (refresh, opening a chat) updates the existing
  // items in place instead of rebuilding them.
  function renderListItems() {
    if (state.chats.length === 0) {
      // A non-live view's empty wording differs from the live list's
      // (the "New Chat" hint belongs to live mode — New Chat is
      // hidden there).
      renderEmptyItem(el.chatList, "empty", EMPTY_TEXT_BY_MODE[state.viewMode]
        || EMPTY_TEXT_BY_MODE.live);
      return;
    }
    domRenderList(el.chatList, state.chats, (chat) => chat.id,
      (chat) => buildChatItem(chat));
  }

  // One chat list item: the two-line item button, the three-dots
  // flyout trigger, and a right-click handler that opens the same
  // flyout anchored to the row. Built once per chat id; later
  // renders call `update` to mutate the
  // node in place (the click handlers read the id from the node's
  // dataset, so a reused item keeps working).
  function buildChatItem(chat) {
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    // Two-line layout: the name and the date stack in a column inside
    // the item button (name on the first line, date on the second).
    const title = h("span", { class: "chat-item-title" });
    const meta = h("span", { class: "meta" });
    // The queued-count badge: shown only when the chat has messages
    // waiting in its queue (``queuedCount`` comes from the chat list
    // payload; the queued text itself never leaves the server).
    const queueBadge = h("span", { class: "chat-item-queued",
                                   hidden: true });
    const button = h("button", {
      type: "button",
      class: "item-button",
      on: { click: () => open(li.dataset.chatId) },
    }, h("span", { class: "item-stack chat-item-stack" }, title, meta, queueBadge));
    // Live-mode rows are draggable; non-live-view rows are not (the
    // dragstart handler reads the id from the node's dataset, so a
    // reused item keeps working across keyed re-renders — the mode is
    // read at event time, never baked into the node).
    const li = h("li", {
      dataset: { chatId: chat.id },
      draggable: true,
      on: {
        dragstart: (event) => onChatDragStart(event, li.dataset.chatId),
        dragend: onChatDragEnd,
        // Right-click anywhere on the row opens the same flyout the
        // three-dots button opens (the native context menu is
        // suppressed), anchored AT THE CURSOR: the point argument
        // seats the menu's corner at the cursor with viewport-edge
        // flips (popover-position.js positionAnchoredPopover). The
        // DnD-style shim events carry plain properties, so
        // clientX/clientY are read
        // with a presence guard — without them the menu falls back to
        // the row anchor. Like the other handlers, the id is read
        // from the node's dataset at event time so a reused item
        // keeps working across keyed re-renders.
        contextmenu: (event) => {
          if (event.preventDefault) event.preventDefault();
          const point = (typeof event.clientX === "number"
                         && typeof event.clientY === "number")
            ? { x: event.clientX, y: event.clientY } : null;
          openRowMenu(li.dataset.chatId, li, point);
        },
      },
    }, button);
    // The row's three-dots flyout trigger: a SECOND child of the li
    // (the item button stays children[0]), an always-visible plain
    // icon (chat.css), and it must not swallow the row's open click —
    // its handler stops propagation. Every view carries one: the
    // do-later view's rows offer the restore + archive actions, and
    // the archived view's rows offer Delete.
    const rowMenu = h("button", {
      type: "button",
      class: "chat-row-menu-button icon-only",
      title: "Chat actions",
      html: rowMenuIcon,
      on: { click: (event) => {
        if (event.stopPropagation) event.stopPropagation();
        openRowMenu(li.dataset.chatId, rowMenu);
      } },
    });
    // h()'s plain-property path cannot set aria-label (the hyphenated
    // key would land as an own property, not an attribute); set it the
    // way the partial does.
    rowMenu.setAttribute("aria-label", "Chat actions");

    function update(next) {
      li.classList.toggle("selected", next.id === state.selected);
      setItemTitle(button, title, next.title);
      meta.textContent = formatDate(next.updated);
      const queued = next.queuedCount || 0;
      queueBadge.textContent = String(queued);
      queueBadge.hidden = queued <= 0;
      // The flyout button is present in every view mode (its menu's
      // options follow the mode); only the drag affordance is
      // live-mode-only.
      const mode = state.viewMode;
      if (!rowMenu.parentNode) {
        li.appendChild(rowMenu);
      }
      li.draggable = mode === "live";
    }

    update(chat);
    return { key: chat.id, node: li, update };
  }

  // setItemTitle lives in chat-helpers.js (loaded before this file).

  // Update one chat list item's title in place, without re-rendering the
  // list (a full renderList() would flicker and could jump the scroll).
  // The item is located by its keyed dataset marker (the keyed render
  // stamps every item with its chat id).
  function updateListItemTitle(chatId, title) {
    const index = state.chats.findIndex((c) => c.id === chatId);
    if (index === -1) return;
    const li = el.chatList.querySelector(
      '[data-chat-id="' + chatId + '"]');
    if (!li) return;
    const titleSpan = li.querySelector(".chat-item-title");
    if (!titleSpan) return;
    const button = li.querySelector(".item-button");
    if (button) setItemTitle(button, titleSpan, title);
    else titleSpan.textContent = title || "Chat";
  }

  // Drag-and-drop wiring: the list is the drop target; the
  // per-item handlers live on the <li>s built by buildChatItem. Called
  // from chat.js's wire().
  function wireList() {
    el.chatList.addEventListener("dragover", onChatDragOver);
    el.chatList.addEventListener("dragleave", onChatDragLeave);
    el.chatList.addEventListener("drop", onChatDrop);
  }

  return { renderList: renderListItems, updateListItemTitle, wireList };
}