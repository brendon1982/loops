"use strict";

// Chat view orchestrator: state, module construction and wiring. The
// UI-state toggles and panel sync live in chat-panels.js; the helper,
// list, status, stream, message, action and placeholder modules are all
// loaded before this file.

// The view mode the row flyout belongs to: "live" routes to the
// do_later instance (the live rows' flyout carries the do-later +
// archive actions); each non-live mode routes to its own instance.
function statusOf(mode) {
  return mode === "archived" ? "archived" : "do_later";
}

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
    btnToggleDoLater: byId("btn-toggle-do-later"),
    btnToggleArchive: byId("btn-toggle-archive"),
    "chat-list-search-do_later": byId("chat-list-search-do_later"),
    "chat-list-search-archived": byId("chat-list-search-archived"),
    "chat-list-search-do_later-input":
      byId("chat-list-search-do_later-input"),
    "chat-list-search-archived-input":
      byId("chat-list-search-archived-input"),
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
    // The sidebar's view mode (chat-status.js owns the flip): "live"
    // renders the catalogue; a non-live status ("do_later" /
    // "archived") renders that status's listing, fetched into the
    // same state.chats field.
    viewMode: "live",
  };

  // The UI-state toggles and panel sync (Stop button, composer,
  // watch-pending / stop-flag setters, scheduleScroll, the empty-state
  // / thread panels) live in chat-panels.js: one module constructed
  // below, after the subagents / attachments / queue modules its reset
  // path drives.

  // Lazy windowed rendering (chat-window.js): constructed with the
  // shared state object and chat-messages.js's node builder, so
  // prepended messages render identically to appended ones.
  let windowModule;
  // The turn-running placeholder (chat-thinking.js): an ephemeral
  // bubble in the message thread. The panel sync (chat-panels.js)
  // hides it when the selection is dropped so no ghost survives a
  // chat switch.
  const thinking = createChatThinkingModule({ el });
  // The per-message overflow menu (chat-message-menu.js): constructed
  // here, but the branch flow's open/renderList seams dispatch to the
  // actions module constructed further down (the same deferral pattern
  // as scheduleScroll below).
  // The ephemeral explanation readouts (chat-message-explanation.js):
  // the per-message menu's "Explain" action renders its answer through
  // this seam. DOM-only — nothing persists, gone on chat re-open.
  const explanations = createChatMessageExplanationModule();
  const messageMenu = createChatMessageMenuModule({
    el, state, api,
    openLightbox: (attachment) => attachments.openLightbox(attachment),
    // The read_image path fallback: the guarded image route opens in
    // the same lightbox (chat-attachments.js openLightboxUrl).
    openLightboxUrl: (url, name) => attachments.openLightboxUrl(url, name),
    renderExplanation: (call, anchor, text) =>
      explanations.renderExplanation(call, anchor, text),
    renderPendingExplanation: (call, anchor) =>
      explanations.renderPendingExplanation(call, anchor),
    removePendingExplanation: (call, anchor) =>
      explanations.removePendingExplanation(call, anchor),
    callbacks: {
      renderList: () => renderList(),
      openChat: (chatId) => actions.open(chatId),
    },
  });
  const messages = createChatMessagesModule({
    el, state, window: { attach: () => windowModule.attach() },
    openLightbox: (attachment) => attachments.openLightbox(attachment),
    thinking,
    // The menu seams: open it anchored to the clicked dots icon, or at
    // the right-click cursor point (a {x, y} object; the menu seats
    // points at the cursor, nodes below-left). The message-level path
    // rides the message's bubble wrapper (third argument) so the menu's
    // per-tool action registry can read its annotations; the per-call
    // path carries the call context ({call, toolName, bubbleDiv}) and
    // opens the per-call menu (only that one call's registry actions).
    onMessageMenu: (anchor, message, wrapper, toolCallContext) =>
      messageMenu.open(anchor, message, wrapper, toolCallContext),
    // Lazy seam: `panels` (chat-panels.js, constructed further down)
    // owns the deferral; the wrapper keeps this construction safe
    // before its initialization.
    scheduleScroll: (fn) => scheduleScroll(fn),
  });
  windowModule = createChatWindowModule({
    el, state, buildMessageNode: messages.buildMessageNode,
  });
  const appendMessage = messages.appendMessage;
  const renderMessages = messages.renderMessages;
  const markCompactedSet = messages.markCompactedSet;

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
    // A non-live view owns the sidebar: the status rows in
    // state.chats stay on screen and the status module's live stash
    // is updated IN PLACE (contents, not reference) so leaving the
    // mode restores the rows this fetch brought back instead of the
    // ones it replaced. The selection is likewise untouched — a
    // non-live view keeps its own open chat — and the panels already
    // mirror it, so neither the render nor the selection-drop logic
    // runs while the mode is on.
    if (state.viewMode !== "live") {
      for (const mod of Object.values(statusModules)) {
        mod.absorbLive(data.chats);
      }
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

  // The UI-state toggles and panel sync (chat-panels.js) are
  // constructed further down, once the module instances its no-selection
  // reset drives exist. The seam below is the deferral indirection the
  // messages module captures now: `scheduleScroll` is a function
  // declaration (hoisted) that dispatches to the panels module's
  // implementation once it exists (production rAF, tests inject a
  // synchronous scheduler through the module deps).
  let panels = null;
  function scheduleScroll(fn) {
    if (panels) {
      panels.scheduleScroll(fn);
      return;
    }
    (deps.scheduleScroll || ((f) => requestAnimationFrame(f)))(fn);
  }
  // Same deferral pattern for the panel setters the actions and stream
  // modules capture: hoisted declarations dispatching to the panels
  // instance once it is constructed below.
  function setTurnRunning(running) { panels.setTurnRunning(running); }
  function setWatchPending(pending) { panels.setWatchPending(pending); }
  function setStopFlagged(flagged) { panels.setStopFlagged(flagged); }
  function syncPanels() { panels.syncPanels(); }
  // Show the thread panel up front (open path): a bottom-pin against a
  // hidden scroll container is a silent no-op, so the thread must be
  // visible before renderMessages pins the view — show the thread,
  // then pin.
  function showThread() { panels.setPanelVisible(true); }

  // The commands (open, create, remove, send, stop, cancelWatch) live
  // in chat-actions.js; constructed with the shared element map and
  // state object and the shell functions the commands drive.
  const actions = createChatActionsModule({
    el, state, api, confirm: confirmFn, stream,
    callbacks: {
      showThinking: thinking.showThinking,
      hideThinking: thinking.hideThinking,
      setTurnThinkingMode: thinking.setThinkingMode,
      renderMessages, setTurnRunning, setWatchPending,
      setStopFlagged, syncPanels, showThread, renderList,
      applyChatRecord, dropLocalChat, closePreviousChatStream,
      clearComposerTray: () => {
        attachments.clearAttachments();
        queue.setQueued([]);
      },
      setQueued: (queued) => queue.setQueued(queued),
      // The send path's promote-on-send local apply (the actions
      // module only triggers it): routes to the do_later instance —
      // the promotion apply exits ANY non-live view (its own exit is
      // a no-op when it holds no stash), inserts into the live
      // catalogue and keeps the selection.
      applyPromotion: (chatId, record, message) =>
        statusModules.do_later.applyPromotion(chatId, record, message),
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

  // The view-mode machinery (per-status toggles, status list fetch,
  // row flyout, status transitions and promotions) lives in
  // chat-status.js: ONE module instance per non-live status, each
  // owning its own paging state, live stash and search strip.
  function statusModuleFor(statusKey) {
    return createChatStatusModule({
      status: statusKey, el, state, api, render: renderList,
      schedule: scheduleScroll,
      onDropChat: dropLocalChat,
      // The row flyout's Delete option runs the header Delete's path
      // (confirm + DELETE + dropLocalChat); the prompt names the
      // chat from the shared catalogue.
      onDeleteChat: (chatId) => remove(chatId),
      onPromotedChat: (chatId, record) => {
        if (record) applyChatRecord(record);
      },
    });
  }
  const statusModules = {
    do_later: statusModuleFor("do_later"),
    archived: statusModuleFor("archived"),
  };
  // Cross-instance seam: a mode flip / promotion on one instance
  // exits every other instance's view. Bound after construction.
  const statusShell = { statusInstances: () => Object.values(statusModules) };
  for (const mod of Object.values(statusModules)) mod.setShell(statusShell);

  const list = createChatListModule({
    el, state, api, refresh, renderList, open, remove,
    // Forwards the optional cursor point (right-click anchoring):
    // undefined simply means node-anchored (the three-dots path).
    openRowMenu: (chatId, button, point) =>
      statusModules[statusOf(state.viewMode)]
        .openRowMenu(chatId, button, point),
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

  // The panels module is constructed here, once every module its
  // no-selection reset drives exists (attachments, queue,
  // subagents, window, messages, thinking, stream).
  panels = createChatPanelsModule({
    el, state, messages, thinking,
    window: windowModule, attachments, queue, subagents, stream,
    scheduleScroll: deps.scheduleScroll,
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
      setTurnThinkingMode: thinking.setThinkingMode,
      renderMessages, renderList, refresh, markCompactedSet,
      setWatchPending, setStopFlagged, refreshQueue: queue.refresh,
      appendQueueRow: queue.appendRow, removeQueueRow: queue.removeRow,
      clearQueue: queue.clear,
      updateListItemTitle: (chatId, title) => list.updateListItemTitle(chatId, title),
      dropSelectedChat: dropLocalChat, applyChatRecord: applyChatRecord,
      applyStatusEvent: (chatId, statusKey, record) =>
        statusModules[statusKey].applyPromotion(chatId, record),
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
    // In a non-live view state.chats holds THAT STATUS's rows, so
    // dropping there alone would leave the live catalogue (the stash)
    // carrying a chat the server has since moved out of live. Drop it
    // from the stash too: the view's row leaves through the splice
    // below, and the mode exit restores a catalogue that never
    // contained the chat.
    if (state.viewMode !== "live") {
      for (const mod of Object.values(statusModules)) {
        mod.dropStashedLive(chatId);
      }
    }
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
    // The status toggles (their glyphs are painted by the modules'
    // shared header paint, which re-paints on every mode flip) and the
    // row flyout's outside-click/Escape dismissal live in
    // chat-status.js.
    for (const mod of Object.values(statusModules)) {
      mod.wire();
      mod.wireOutside();
    }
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
    // The per-message menu's outside-dismissal listeners.
    messageMenu.wire();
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

