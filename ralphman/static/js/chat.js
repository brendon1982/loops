"use strict";

// Chat view orchestrator: state, UI-state toggles, panel sync and the
// module wiring. The helper, list, archive, stream, message, action and
// placeholder modules are all loaded before this file.

function createChatModule(deps) {
  const { api, confirm: confirmFn, stream } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    chatList: byId("chat-list"),
    btnAttachFile: byId("btn-attach-file"),
    chatEmpty: byId("chat-empty"),
    chatThread: byId("chat-thread"),
    chatTitle: byId("chat-title"),
    chatContextMeter: byId("chat-context-meter"),
    chatMessages: byId("chat-messages"),
    chatInput: byId("chat-input"),
    chatWatchPending: byId("chat-watch-pending"),
    btnCancelWatch: byId("btn-cancel-watch"),
    btnNewChat: byId("btn-new-chat"),
    btnToggleArchive: byId("btn-toggle-archive"),
    archiveSearchRow: byId("chat-archive-search"),
    archiveSearch: byId("chat-archive-search-input"),
    btnSendChat: byId("btn-send-chat"),
    btnDeleteChat: byId("btn-delete-chat"),
    btnStopChat: byId("btn-stop-chat"),
  };

  const state = {
    chats: [],
    selected: null,   // id of the currently open chat (null = none)
    turnRunning: false, // a turn is running for the selected chat
    // Parked state: the open chat has a dangling parkable call (a
    // watch subscription or a subagent batch — server-provided
    // watchPending flag). While true the waiting indicator shows and
    // sends join the queue until the delivery answers or is cancelled.
    watchPending: false,
    // The queued messages of the open chat, oldest first (records
    // rendered by chat-queue.js).
    queued: [],
    // The chat-level stop flag (server-provided stopFlagged). While
    // true the Stop button stays visible: the dispatcher suppresses
    // resume turns until the user clears the flag.
    stopFlagged: false,
    // Seqs already rendered, for dedupe on replay (dom.js).
    seqTracker: createSeqTracker(),
    // Per-chat expansion state for collapsible tool bubbles, keyed by
    // message seq; cleared on chat switch (opening a chat starts all
    // collapsed), restored on reconnect refetch.
    expandedSeqs: new Set(),
    // { id } while a chat-list drag is in flight (no `from` field:
    // the chat list has no columns).
    dragging: null,
    // Lazy windowed rendering: the full transcript of the open chat,
    // and the index of the oldest rendered message (0 = everything).
    // Reset on chat switch.
    allMessages: [],
    renderedFrom: 0,
    // The sidebar's view mode (chat-archive.js owns the flip): false
    // renders the live catalogue; true renders the archive listing,
    // fetched into the same state.chats field.
    archiveMode: false,
  };

  // The Stop button is visible whenever the chat is in a stoppable
  // state — a turn is running, a watch is pending, or the chat-level
  // stop flag is set — not only while a turn is running.
  function updateStopButton() {
    if (!el.btnStopChat) return;
    const stoppable = state.turnRunning || state.watchPending
      || state.stopFlagged;
    setHidden(el.btnStopChat, !stoppable);
  }

  function setTurnRunning(running) {
    state.turnRunning = running;
    updateStopButton();
    updateComposerEnabled();
  }

  // Only a running turn disables Send. When the chat is not running —
  // idle, parked, or carrying the durable stop flag — Send stays
  // enabled: the server accepts (and enqueues) sends in every one of
  // those states, and the Enter key already sends while the button
  // would be disabled, so the button must match. All composer state
  // derives here, refreshed by every flag setter (setTurnRunning,
  // setWatchPending, setStopFlagged) so the Stop button's visibility
  // (updateStopButton) and the composer can never drift apart.
  function updateComposerEnabled() {
    if (el.btnSendChat) {
      el.btnSendChat.disabled = state.turnRunning;
    }
    if (el.chatInput) {
      el.chatInput.disabled = false;
    }
    if (el.chatWatchPending) {
      setHidden(el.chatWatchPending, !state.watchPending);
    }
    // The cancel button pairs with the waiting indicator — the
    // escape hatch while the chat is parked (watch or subagent).
    if (el.btnCancelWatch) {
      setHidden(el.btnCancelWatch, !state.watchPending);
    }
    updateStopButton();
  }

  // Parked state: set the flag from the server's authoritative chat
  // record and refresh the composer UI. Called on chat open and on the
  // reconnect reconcile; cleared on chat switch.
  function setWatchPending(pending) {
    state.watchPending = Boolean(pending);
    updateComposerEnabled();
  }

  // Mirror the server's durable chat-level stop flag into the UI
  // (chat open + reconnect reconcile). The composer refreshes too:
  // while the chat is not running, Send stays enabled whether or not
  // the flag is set (the server accepts and enqueues flagged sends).
  function setStopFlagged(flagged) {
    state.stopFlagged = Boolean(flagged);
    updateStopButton();
    updateComposerEnabled();
  }

  // Lazy windowed rendering (chat-window.js): constructed with the
  // shared state object and chat-messages.js's node builder, so
  // prepended messages render identically to appended ones.
  let windowModule;
  // The turn-running placeholder (chat-thinking.js): an ephemeral
  // bubble in the message thread. syncPanels hides it when the
  // selection is dropped so no ghost survives a chat switch.
  const thinking = createChatThinkingModule({ el });
  const messages = createChatMessagesModule({
    el, state, window: { attach: () => windowModule.attach() },
    openLightbox: (attachment) => attachments.openLightbox(attachment),
    thinking,
    scheduleScroll,
  });
  windowModule = createChatWindowModule({
    el, state, buildMessageNode: messages.buildMessageNode,
  });
  const appendMessage = messages.appendMessage;
  const renderMessages = messages.renderMessages;
  const markCompactedSet = messages.markCompactedSet;

  // Strip-layout guard (watch-pending banner): start observing the
  // scroll container once the thread is visible, so a strip toggling
  // inside .chat-scroll never unpins a bottom-pinned view (the
  // invariant lives in dom.js createScrollBottomGuard).
  let scrollGuardStarted = false;
  function maybeStartScrollGuard() {
    if (scrollGuardStarted) return;
    if (el.chatThread && !el.chatThread.hidden) {
      scrollGuardStarted = true;
      messages.startScrollGuard();
    }
  }

  // Deferral seam for the messages module's scroll guard: production
  // defaults to rAF (one frame before paint, so no intermediate frame
  // shows the jump); tests pass a synchronous scheduler through the
  // module deps so the re-pin lands within flush().
  function scheduleScroll(fn) {
    (deps.scheduleScroll || ((f) => requestAnimationFrame(f)))(fn);
  }

  // The context meter is rendered by renderContextMeter in
  // chat-helpers.js (loaded before this file).

  // Show either the "Select a chat" empty state or the open chat thread.
  function setPanelVisible(visible) {
    setHidden(el.chatEmpty, visible);
    setHidden(el.chatThread, !visible);
    if (visible) maybeStartScrollGuard();
  }

  // Single source of truth for panel visibility: derive it from
  // state.selected so the panels can never drift out of sync. When no chat
  // is selected, clear any stale thread content (title, messages) so a
  // deleted chat leaves no ghost behind.
  function syncPanels() {
    // The Delete Chat button is only meaningful with a chat open; mirror
    // the Send button's disabled-when-inapplicable pattern.
    if (el.btnDeleteChat) {
      el.btnDeleteChat.disabled = !state.selected;
    }
    if (state.selected) {
      setPanelVisible(true);
      // Push-driven subagent state: the dialog never survives a chat
      // switch (close it); otherwise re-check the new selection's run
      // list so the header button's visibility follows it.
      if (subagents.isOpen()) subagents.close();
      subagents.checkRuns(state.selected);
      return;
    }
    if (subagents.isOpen()) subagents.close();
    // No selection: the header button hides (no fetch).
    subagents.checkRuns(null);
    setPanelVisible(false);
    state.seqTracker.reset();
    state.expandedSeqs.clear();
    // Lazy windowing: drop the retained transcript and the
    // window bookkeeping, and stop the scroll-up prepend listener so a
    // stale chat can never prepend into the empty thread.
    state.allMessages = [];
    state.renderedFrom = 0;
    windowModule.detach();
    // Parked state: no chat selected means no parked state; clear the
    // flag so the waiting indicator and the composer reset with the
    // thread.
    setWatchPending(false);
    // Attachments never leak across chats: the pending tray is cleared
    // with the thread.
    attachments.clearAttachments();
    // Nor do queued messages: the strip empties with the thread.
    queue.setQueued([]);
    // No chat selected: attach the single EventSource to the global
    // "chats" channel so chat_reordered events from other
    // tabs still reach the list. attach(null) would leave the stream
    // closed and the list deaf to reorders.
    if (stream) stream.attachChannel("chats");
    setTurnRunning(false);
    el.chatTitle.textContent = "Chat";
    renderContextMeter(el.chatContextMeter, null);
    clear(el.chatMessages);
    thinking.hideThinking();
  }

  // Close `prev`'s chat stream when the selection moves elsewhere (or
  // away entirely): the registry keys each attachment independently and
  // an attach() never closes another key, so without this every visited
  // chat keeps an EventSource alive until the browser's per-origin
  // connection cap stalls new requests. Only `chat:` keys are touched.
  function closePreviousChatStream(prev, next) {
    if (!stream || !prev || prev === next) return;
    stream.closeKey("chat:" + prev);
  }

  // One initial fetch per page load; later catalogue changes ride the
  // global "chats" channel events. refresh() stays the explicit entry
  // point for paths that genuinely mutate the catalogue.
  let catalogueLoaded = false;

  async function ensureLoaded() {
    if (catalogueLoaded) return;
    await refresh();
  }

  async function refresh() {
    const data = await api.listChats();
    catalogueLoaded = true;
    // Archive mode owns the sidebar: the archive rows in state.chats
    // stay on screen and the archive module's live stash is updated IN
    // PLACE (contents, not reference) so leaving the mode restores the
    // rows this fetch brought back instead of the ones it replaced.
    // The selection is likewise untouched — the archive view keeps its
    // own open chat — and the panels already mirror it, so neither the
    // render nor the selection-drop logic runs while the mode is on.
    if (state.archiveMode) {
      archive.absorbLive(data.chats);
      return;
    }
    state.chats = data.chats;
    const prevSelection = state.selected;
    // The selected chat may have been deleted elsewhere; drop the selection.
    if (state.selected && !state.chats.some((c) => c.id === state.selected)) {
      state.selected = null;
    }
    renderList();
    syncPanels();
    // Attach the chat stream for the selected chat. The registry keys
    // every attachment independently, so this is a per-key no-op when
    // the chat stream is already live and never disturbs the board
    // view's permanent channel stream (or the global "chats" channel
    // stream syncPanels() attaches with no selection). A selection that
    // moved (or was dropped) closes the stale chat stream first, so a
    // deleted chat's stream does not linger.
    if (stream) {
      closePreviousChatStream(prevSelection, state.selected);
      if (state.selected) stream.attach(state.selected);
    }
  }

  // The commands (open, create, remove, send, stop, cancelWatch) live
  // in chat-actions.js; constructed with the shared element map and
  // state object and the shell functions the commands drive.
  const actions = createChatActionsModule({
    el, state, api, confirm: confirmFn, stream,
    callbacks: {
      showThinking: thinking.showThinking,
      hideThinking: thinking.hideThinking,
      renderMessages, setTurnRunning, setWatchPending,
      setStopFlagged, syncPanels, renderList, applyChatRecord,
      dropLocalChat, closePreviousChatStream,
      clearComposerTray: () => {
        attachments.clearAttachments();
        queue.setQueued([]);
      },
      setQueued: (queued) => queue.setQueued(queued),
      // The send path's unarchive-on-send local apply (the actions
      // module only triggers it).
      applyUnarchive: (chatId, record, message) =>
        archive.applyUnarchive(chatId, record, message),
      hasAttachments: () => attachments.hasAttachments(),
      getAttachments: () => attachments.getAttachments(),
      clearAttachments: () => attachments.clearAttachments(),
    },
    // Late-wired seam: the stream module is constructed further down,
    // so its reconcile is assigned here once it exists. The stop
    // command runs a one-shot reconcile after a successful stop
    // (chat-actions.js stop()).
    reconcile: null,
  });
  const { open, create, remove, send, stop, cancelWatch } = actions;

  // The view-mode machinery (archive toggle, archive list fetch, row
  // flyout, archive/unarchive local applies) lives in chat-archive.js.
  const archive = createChatArchiveModule({
    el, state, api, render: renderList, schedule: scheduleScroll,
    onArchivedChat: dropLocalChat,
    onUnarchivedChat: (chatId, record) => {
      if (record) applyChatRecord(record);
    },
  });

  const list = createChatListModule({
    el, state, api, refresh, renderList, open, remove,
    openRowMenu: (chatId, button) => archive.openRowMenu(chatId, button),
  });

  // Image attachments (composer side): the pending tray, the attach
  // paths (paperclip, drag-and-drop, paste) and the lightbox live in
  // chat-attachments.js. send() reads the pending payload from it and
  // clears it on success / chat switch.
  const attachments = createChatAttachmentsModule({
    el, state,
  });

  // The subagents dialog (chat-subagents.js): the header button joins
  // the icon table below; the module owns the dialog itself.
  const elBtnSubagents = byId("btn-subagents-chat");
  const subagentIconButton =
    [elBtnSubagents, icon("cpu-chip"), "afterbegin"];
  const subagents = createChatSubagentsModule({
    api, state,
  });

  // The queue strip (messages sent while a turn runs): rendered from
  // the chat record's `queued` list by chat-queue.js. The stream
  // handlers patch the strip in place (appendQueueRow/removeQueueRow/
  // clearQueue below); refresh() only runs on the recovery paths.
  const queue = createChatQueueModule({
    state, api,
  });

  // Event-stream wiring + reconcile safety net: the module lives in
  // chat-stream.js. Constructed after the list module so the
  // chat_updated handler can patch list items in place.
  const streamModule = createChatStreamModule({
    el, state, api, stream, subagents,
    callbacks: {
      appendMessage, setTurnRunning, renderContextMeter,
      showThinking: thinking.showThinking,
      hideThinking: thinking.hideThinking,
      renderMessages, renderList, refresh, markCompactedSet,
      setWatchPending, setStopFlagged, refreshQueue: queue.refresh,
      appendQueueRow: queue.appendRow, removeQueueRow: queue.removeRow,
      clearQueue: queue.clear,
      updateListItemTitle: (chatId, title) => list.updateListItemTitle(chatId, title),
      dropSelectedChat: dropLocalChat, applyChatRecord: applyChatRecord,
      applyUnarchiveEvent: (chatId) => archive.applyUnarchive(chatId, null),
    },
  });

  // The actions module's reconcile seam points at the stream module's
  // safety net (created above).
  actions.setReconcile(streamModule.reconcile);

  // Keyed rendering (dom.js renderList, implemented in chat-list.js):
  // the list is reconciled by chat id, so re-renders update items in
  // place instead of rebuilding them.
  function renderList() {
    list.renderList();
  }

  // Drop a chat from the catalogue in place (no refetch). When it is
  // the selected one, close its stream and reset the panels. Idempotent:
  // an unknown id is a no-op.
  function dropLocalChat(chatId) {
    // In archive mode state.chats holds the ARCHIVE rows, so dropping
    // there alone would leave the live catalogue (the stash) carrying a
    // chat the server has since archived. Drop it from the stash too:
    // the archive row leaves through the splice below, and the mode
    // exit restores a catalogue that never contained the chat.
    if (state.archiveMode) archive.dropStashedLive(chatId);
    const index = state.chats.findIndex((c) => c.id === chatId);
    if (index === -1) return;
    state.chats.splice(index, 1);
    const wasSelected = state.selected === chatId;
    if (wasSelected) {
      // Closing the stream before dropping the selection keeps a
      // deleted chat's EventSource from lingering.
      closePreviousChatStream(state.selected, null);
      state.selected = null;
    }
    renderList();
    if (wasSelected) syncPanels();
  }

  // Apply a chat record in place: patch the existing entry or insert a
  // new one, then re-sort and re-render. Idempotent by chat id, so the
  // optimistic local apply and the server event converge.
  function applyChatRecord(record) {
    const chat = state.chats.find((c) => c.id === record.id);
    if (chat) {
      Object.assign(chat, record);
    } else {
      state.chats.push({ queuedCount: 0, ...record });
    }
    sortChats(state.chats);
    renderList();
  }

  function wire() {
    paintButtonIcons(buildIconButtonTable(el, subagentIconButton));
    el.btnNewChat.addEventListener("click", create);
    // The archive toggle (its glyph is painted by the module's own
    // header paint, which re-paints on every mode flip) and the row
    // flyout's outside-click/Escape dismissal live in chat-archive.js.
    archive.wire();
    archive.wireOutside();
    el.btnDeleteChat.addEventListener("click", () => {
      if (state.selected) remove(state.selected);
    });
    el.btnSendChat.addEventListener("click", send);
    if (el.btnStopChat) {
      el.btnStopChat.addEventListener("click", stop);
    }
    if (el.btnCancelWatch) {
      el.btnCancelWatch.addEventListener("click", cancelWatch);
    }
    // The subagents header button: opens the dialog for the selected
    // chat (the button is hidden unless the chat has at least one
    // run — the subagents module owns that visibility). The partial's
    // button id is btn-subagents-chat; wire the resolved element.
    if (elBtnSubagents) {
      elBtnSubagents.addEventListener("click", () => {
        if (state.selected) subagents.open(state.selected);
      });
    }
    el.chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        send();
      }
    });
    // Drag-and-drop wiring: the list is the drop target; the
    // per-item handlers live on the <li>s built by chat-list.js.
    list.wireList();
    // Attachment wiring: paperclip, drag-and-drop, paste, lightbox.
    attachments.wire();
    // Queue strip wiring: the row delete buttons (one delegated
    // listener on the row container).
    queue.wire();
    streamModule.wireStream();
  }

  return { refresh, ensureLoaded, renderList, renderMessages,
           open: actions.open, create: actions.create,
           remove: actions.remove, send: actions.send, stop: actions.stop,
           wire, reconcile: streamModule.reconcile, state };
}

// Registration (registry.js): the chat view refreshes when navigated to
// (and once at boot); it is never refreshed on a timer.
registerView("chat", createChatModule, {
  viewId: "chat-view",
  refresh: (mod) => mod.refresh(),
  // One initial fetch per page load; later catalogue changes ride the
  // "chats" channel events. refresh() stays the explicit entry point
  // for the reorder snap-back path (and any other genuine refetch).
  onShow: (mod) => mod.ensureLoaded(),
});

