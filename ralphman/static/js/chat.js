"use strict";

// Chat view orchestrator (goal CS4): state, CRUD, the composer and the
// module wiring. The pure helpers live in chat-helpers.js, the sidebar
// list + drag-and-drop in chat-list.js, the event-stream wiring +
// reconcile safety net in chat-stream.js, and the message-thread
// rendering in chat-messages.js (all loaded before this file).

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
    chatMessage: byId("chat-message"),
    btnDismissMessage: byId("btn-dismiss-message"),
    chatWatchPending: byId("chat-watch-pending"),
    btnCancelWatch: byId("btn-cancel-watch"),
    btnNewChat: byId("btn-new-chat"),
    btnSendChat: byId("btn-send-chat"),
    btnDeleteChat: byId("btn-delete-chat"),
    btnStopChat: byId("btn-stop-chat"),
  };

  const state = {
    chats: [],
    selected: null,   // id of the currently open chat (null = none)
    turnRunning: false, // a turn is running for the selected chat
    // Watch parking: the open chat has a dangling watch call (server-provided
    // watchPending flag on the chat record). While true the composer is
    // disabled and the waiting indicator shows; the server rejects
    // sends in this state anyway.
    watchPending: false,
    // The queued messages of the open chat, oldest first
    // ({ id, text, created } records — rendered by chat-queue.js in
    // the queue strip above the attachment tray).
    queued: [],
    // The chat-level stop flag (server-provided stopFlagged on
    // the chat record). While true the Stop button stays visible: the
    // dispatcher suppresses resume turns for this chat until the user
    // clears the flag (a new message or cancel-watch).
    stopFlagged: false,
    // Seqs already rendered, for dedupe on replay (dom.js).
    seqTracker: createSeqTracker(),
    // Per-chat expansion state for collapsible tool bubbles, keyed by
    // message seq. A full re-render (reconnect refetch) restores the
    // bubbles the user had expanded; opening a different chat starts
    // fresh (all collapsed) because the set is cleared on chat switch.
    expandedSeqs: new Set(),
    // { id } while a chat-list drag is in flight. The chat
    // list has no columns, so no `from` field is needed (board.js's
    // state.dragging carries one because cards move between columns).
    dragging: null,
    // Lazy windowed rendering: the full transcript of the
    // open chat, and the index of the oldest currently-rendered
    // message (0 = everything rendered). renderMessages sets both;
    // syncPanels/open reset them on chat switch.
    allMessages: [],
    renderedFrom: 0,
  };

  // -- event-stream wiring ------------------------------------------------
  // The stream subscriptions and the turn-state safety net (reconcile)
  // live in chat-stream.js (loaded before this file). The module is
  // constructed here with the shared state object (state.selected and
  // state.turnRunning stay in state, not duplicated) and the callbacks
  // the stream handlers drive. wire() calls streamModule.wireStream().

  // The Stop button is visible whenever the chat is in a
  // stoppable state — a turn is running, a watch is pending, or the
  // chat-level stop flag is set — not only while a turn is running
  // (the gap between resume turns is exactly when the old guard left
  // the user with no way out).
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

  // Watch parking: the composer is usable only when no turn is running AND
  // the open chat has no dangling watch call. The server rejects sends
  // while a watch is pending; the UI mirrors that so the user is not
  // typing into a rejected box.
  function updateComposerEnabled() {
    if (el.btnSendChat) {
      el.btnSendChat.disabled = state.turnRunning || state.watchPending;
    }
    if (el.chatInput) {
      el.chatInput.disabled = state.watchPending;
    }
    if (el.chatWatchPending) {
      setHidden(el.chatWatchPending, !state.watchPending);
    }
    // The Cancel watch button pairs with the waiting
    // indicator — the escape hatch while a watch is pending.
    if (el.btnCancelWatch) {
      setHidden(el.btnCancelWatch, !state.watchPending);
    }
    updateStopButton();
  }

  // Watch parking: set the watch-pending flag from the server's authoritative
  // chat record (chat.watchPending) and refresh the composer UI. Called
  // on chat open and on the reconnect reconcile; cleared on chat switch.
  function setWatchPending(pending) {
    state.watchPending = Boolean(pending);
    updateComposerEnabled();
  }

  // Mirror the server's chat-level stop flag into the UI
  // (chat open + reconnect reconcile). The flag is durable; the Stop
  // button stays visible while it is set.
  function setStopFlagged(flagged) {
    state.stopFlagged = Boolean(flagged);
    updateStopButton();
  }

  // Lazy windowed rendering: the scroll-up prepend logic
  // lives in chat-window.js (loaded before chat-messages.js). It is
  // constructed here with the shared state object and the node builder
  // from chat-messages.js, so prepended messages render identically to
  // appended ones. The two modules are constructed together: the
  // messages module gets the window module (to re-arm the scroll
  // listener on each full render) and the window module gets the
  // messages module's builder.
  let windowModule;
  const messages = createChatMessagesModule({
    el, state, window: { attach: () => windowModule.attach() },
    openLightbox: (attachment) => attachments.openLightbox(attachment),
    scheduleScroll,
  });
  windowModule = createChatWindowModule({
    el, state, buildMessageNode: messages.buildMessageNode,
  });
  const appendMessage = messages.appendMessage;
  const renderMessages = messages.renderMessages;
  const markCompactedToolCalls = messages.markCompactedToolCalls;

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
  // is selected, clear any stale thread content (title, messages, message
  // line) so a deleted chat leaves no ghost behind.
  function syncPanels() {
    // The Delete Chat button is only meaningful with a chat open; mirror
    // the Send button's disabled-when-inapplicable pattern.
    if (el.btnDeleteChat) {
      el.btnDeleteChat.disabled = !state.selected;
    }
    if (state.selected) {
      setPanelVisible(true);
      return;
    }
    setPanelVisible(false);
    state.seqTracker.reset();
    state.expandedSeqs.clear();
    // Lazy windowing: drop the retained transcript and the
    // window bookkeeping, and stop the scroll-up prepend listener so a
    // stale chat can never prepend into the empty thread.
    state.allMessages = [];
    state.renderedFrom = 0;
    windowModule.detach();
    // Watch parking: no chat selected means no watch state; clear the flag so
    // the waiting indicator and the composer reset with the thread.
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
    setMessage("");
  }

  // Close the chat stream of `prev` when the selection moves to some
  // other chat (or away entirely, next falsy). The registry keys each
  // attachment independently and an attach() never closes another key,
  // so without this every visited chat keeps an EventSource alive until
  // the browser's per-origin connection cap (~6 on HTTP/1.x) stalls new
  // requests. The key being attached is never closed, and only `chat:`
  // keys are touched: the single "chats" channel stream and the board
  // channel streams are never closed by a chat switch.
  function closePreviousChatStream(prev, next) {
    if (!stream || !prev || prev === next) return;
    stream.closeKey("chat:" + prev);
  }

  // One initial fetch per page load: the catalogue is fetched once when
  // the view first shows; later creations and deletions ride the global
  // "chats" channel events (chat_created / chat_deleted) instead of a
  // refetch on every show. refresh() stays available as an explicit
  // entry point for the paths that genuinely mutate the catalogue.
  let catalogueLoaded = false;

  async function ensureLoaded() {
    if (catalogueLoaded) return;
    await refresh();
  }

  async function refresh() {
    const data = await api.listChats();
    state.chats = data.chats;
    catalogueLoaded = true;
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

  // The sidebar list and its drag-and-drop reorder live in
  // chat-list.js (loaded before this file). The module is constructed
  // here with the shared state object (state.dragging stays in state,
  // not duplicated) and the callbacks the list needs: refresh for the
  // reorder-failure snap-back, setMessage for the error line, and
  // renderList itself (the local function below, which delegates to
  // the list module) so a reorder re-renders through the same entry
  // point as refresh and open.
  const list = createChatListModule({
    el, state, api, refresh, setMessage, renderList, open, remove,
  });

  // Image attachments (composer side): the pending tray, the attach
  // paths (paperclip, drag-and-drop, paste) and the lightbox live in
  // chat-attachments.js. Constructed with the shared state object and
  // the error/info line writer; send() reads the pending payload from
  // it and clears it on success / chat switch.
  const attachments = createChatAttachmentsModule({
    el, state, callbacks: { setMessage },
  });

  // The queue strip (messages sent while a turn runs): rendered from
  // the chat record's `queued` list by chat-queue.js (loaded before
  // this file). Constructed with the shared state object and the error
  // line writer. Push-driven maintenance: the stream handlers patch
  // the strip in place from the `queued` / `queue_removed` /
  // `queue_drained` events (passed through as appendQueueRow /
  // removeQueueRow / clearQueue below); refresh() only runs on the
  // recovery paths.
  const queue = createChatQueueModule({
    state, api, callbacks: { setMessage },
  });

  // Event-stream wiring + reconcile safety net (goal CS3): the module
  // lives in chat-stream.js. It is constructed after the list module so
  // the chat_updated handler can patch list items in place via
  // list.updateListItemTitle (passed through as a callback).
  const streamModule = createChatStreamModule({
    el, state, api, stream,
    callbacks: {
      appendMessage, setTurnRunning, setMessage, renderContextMeter,
      renderMessages, renderList, refresh, markCompactedToolCalls,
      setWatchPending, setStopFlagged, refreshQueue: queue.refresh,
      appendQueueRow: queue.appendRow, removeQueueRow: queue.removeRow,
      clearQueue: queue.clear,
      updateListItemTitle: (chatId, title) => list.updateListItemTitle(chatId, title),
      dropSelectedChat: dropLocalChat, applyChatRecord: applyChatRecord,
    },
  });

  // Keyed rendering (dom.js renderList): the list is reconciled by chat
  // id, so a re-render (refresh, opening a chat) updates the existing
  // items in place instead of rebuilding them. The implementation
  // lives in chat-list.js.
  function renderList() {
    list.renderList();
  }

  // Drop a chat from the catalogue in place (no refetch). When the
  // dropped chat is the selected one, close its stream and reset the
  // panels — the selected-deleted-elsewhere reconciliation that used to
  // hide inside refresh()'s fetch, now driven by chat_deleted events and
  // the delete path. Idempotent: an unknown id is a no-op.
  function dropLocalChat(chatId) {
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

  // Apply a chat record (id, title, position) to the catalogue in place:
  // patch the existing entry or insert a new one, then re-sort and
  // re-render. Idempotent by chat id, so the optimistic local apply and
  // the server's chat_created event converge without a duplicate row.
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

  // chatTitle lives in chat-helpers.js (loaded before this file).

  // formatDate and truncate live in format.js (loaded before this file).

  // isAtBottom/scrollBottom live in dom.js (stick-to-bottom, 40px
  // threshold). The message line can carry a severity class ("error",
  // "warning") so duplicate-ladder lines stand out from plain
  // informational text; domSetMessage always resets the class first, so
  // a later call can never leave a stale severity class behind.
  function setMessage(text, severity) {
    domSetMessage(el.chatMessage, text, severity);
  }

  // Open one chat: fetch it, then apply the record (dom.js loadGuarded).
  // The stale guard covers the user switching chats while the request is
  // in flight; on failure the error goes to the message line via onError.
  // Stale means "the selection *changed* to some other chat while the
  // request was in flight": the selection at open time is captured as
  // `prev`, so a plain switch away from the chat being opened (prev is
  // still the old selection) stays current, while switching to a third
  // chat mid-flight (selected !== prev and !== id) is stale.
  async function open(id) {
    const prev = state.selected;
    await loadGuarded(
      () => api.getChat(id),
      (chat) => {
        // Opening a chat (even the same one again) starts with all tool
        // bubbles collapsed: expansion state never leaks across opens.
        state.expandedSeqs.clear();
        // Lazy windowing: the transcript/window bookkeeping is
        // reset here too, so a failed render can never leave the previous
        // chat's window state behind (renderMessages sets both from the
        // fetched record).
        state.allMessages = [];
        state.renderedFrom = 0;
        state.selected = id;
        el.chatTitle.textContent = chat.title || "Chat";
        // Reconcile the context meter from the refetched record:
        // the server carries the latest stored usage plus the configured
        // window, so the meter is correct after a refresh or reconnect.
        // Live `context_usage` events override it afterwards.
        renderContextMeter(el.chatContextMeter, chat.contextUsage || null);
        renderMessages(chat.messages);
        // Watch parking: the server computes watchPending from the persisted
        // history (dangling watch call); mirror it into the composer UI.
        setWatchPending(chat.watchPending);
        // The durable chat-level stop flag (Stop button state).
        setStopFlagged(chat.stopFlagged);
        // Attachments never leak across chats: opening a chat starts
        // with an empty pending tray.
        attachments.clearAttachments();
        // The queue strip renders the fetched record's queued list
        // (the server populates `queued` in getChat).
        queue.setQueued(chat.queued || []);
        setMessage("");
        // Attach the chat:<id> stream for the newly opened chat and reset
        // the turn UI: the server is the source of truth for whether a
        // turn is running (a turn_started event will re-show the Stop
        // button). The previous chat's stream is closed first: the
        // registry keys every attachment independently and never closes
        // one on another's attach, so every visited chat would keep its
        // own EventSource until the browser's per-origin connection cap
        // stalls the page. The key being attached is never closed.
        if (stream) {
          closePreviousChatStream(prev, id);
          stream.attach(id);
        }
        setTurnRunning(false);
        syncPanels();
        renderList();
      },
      () => state.selected !== prev && state.selected !== id,
      (err) => setMessage(err.message, "error"));
  }

  async function create() {
    try {
      const chat = await api.createChat("New Chat");
      // Optimistic in-place insert: this tab created the record and knows
      // it, so no refetch. The server's chat_created event is idempotent
      // against this local apply.
      applyChatRecord(chat);
      await open(chat.id);
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  async function remove(id) {
    const ok = await confirmFn("Delete this chat?\n\"" + chatTitle(state.chats, id) + "\" will be removed permanently.");
    if (!ok) return;
    try {
      await api.deleteChat(id);
      // Optimistic in-place removal: this tab deleted the record. When
      // it is the open chat, dropLocalChat closes its stream and resets
      // the panels so no EventSource lingers.
      dropLocalChat(id);
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Send a message: the POST returns 202 immediately; the turn runs on a
  // worker thread and its messages arrive as `message` events on the
  // stream. A thinking indicator shows while the turn runs. While a
  // turn is running the same POST enqueues on the server (the queue is
  // drained when the turn ends): the composer clears, the strip updates
  // and the message joins the queue instead of the transcript.
  // Attachments ride the queue like text and are shown as a small
  // indicator on the strip row; the dispatched turn carries them.
  async function send() {
    if (!state.selected || state.watchPending) return;
    const text = el.chatInput.value.trim();
    // A send carries text OR at least one attachment (or both); an
    // empty composer with no attachments is a no-op.
    const hasAttachments = attachments.hasAttachments();
    if (!text && !hasAttachments) return;
    setMessage("");
    try {
      if (state.turnRunning) {
        // The busy send carries attachments like any other: the
        // server queues them with the text and the dispatched turn
        // receives them. The tray clears with the textarea — the
        // bytes rode this POST.
        await api.sendChatMessage(state.selected, text,
          hasAttachments ? attachments.getAttachments() : null);
        el.chatInput.value = "";
        attachments.clearAttachments();
        // No queue refresh here: the server's busy-send path publishes
        // `queued` on the chat's own channel and the strip appends the
        // row in place when the event lands.
        return;
      }
      await api.sendChatMessage(state.selected, text,
        attachments.getAttachments());
      el.chatInput.value = "";
      // The tray clears together with the textarea: the bytes rode
      // this POST, so they are no longer pending.
      attachments.clearAttachments();
      setTurnRunning(true);
      setMessage("Thinking...");
    } catch (err) {
      // The server's error message (e.g. an oversized image) is shown
      // verbatim; the composer keeps its text and attachments so the
      // user can fix and retry.
      setMessage(err.message, "error");
    }
  }

  // Ask the server to stop the chat: cancel the running turn (if any)
  // AND set the chat-level stop flag (the flag suppresses
  // future resume turns; the server returns 200 whenever the chat is
  // in a stoppable state, not only while a turn is running).
  async function stop() {
    if (!state.selected) return;
    if (!state.turnRunning && !state.watchPending && !state.stopFlagged) {
      return;
    }
    try {
      await api.stopChatTurn(state.selected);
      setStopFlagged(true);
      setMessage("Chat stopped. Send a message to resume.");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // The escape hatch while a watch is pending — cancel the
  // chat's pending watch. The server appends the synthetic tool result
  // against the dangling call (the history closes) and clears the
  // stop flag; the returned record is re-rendered so the waiting
  // indicator and the composer reset immediately.
  async function cancelWatch() {
    if (!state.selected || !state.watchPending) return;
    try {
      const chat = await api.cancelWatch(state.selected);
      renderMessages(chat.messages || []);
      setWatchPending(chat.watchPending);
      setStopFlagged(chat.stopFlagged);
      setMessage("Watch cancelled.");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Static button markup for the icon-adorned controls: a table of
  // [button, markup, position] built once at module construction from
  // icon() constants (no user data — the trusted-markup innerHTML
  // rule in dom.js). Icon-only buttons keep their aria-label + title
  // in the partial; the svg itself is aria-hidden. paintButtonIcons
  // applies the table (guarded so a re-wire never duplicates an icon).
  const ICON_BUTTONS = [
    // New Chat: plus icon before the label (the partial owns the text).
    [el.btnNewChat, icon("plus"), "afterbegin"],
    // Send: paper-airplane icon after the label.
    [el.btnSendChat, icon("paper-airplane"), "beforeend"],
    // Stop: stop icon after the label.
    [el.btnStopChat, icon("stop"), "beforeend"],
    // Delete Chat: icon-only compact trash button (the partial owns
    // the aria-label, title and disabled state).
    [el.btnDeleteChat, icon("trash"), "afterbegin"],
    // Attach: paperclip inside the input area (the partial owns the
    // positioning; only the glyph is markup).
    [el.btnAttachFile, icon("paper-clip"), "afterbegin"],
    // Message-line dismiss: x-mark icon in place of the × character.
    [el.btnDismissMessage, icon("x-mark", { size: "sm" }), "afterbegin"],
  ];

  // The icon table entries are [button, markup, prepend]; prepend
  // says whether the icon goes before (true) or after (false) the
  // button's existing label text. The .icon guard keeps a re-wire
  // from duplicating an icon; the innerHTML string concat is safe
  // here because the parsed label is plain text (a text node serialises
  // without markup), and every markup string is a trusted constant.
  function paintButtonIcons() {
    for (const [button, markup, prepend] of ICON_BUTTONS) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = prepend ? markup + button.innerHTML
        : button.innerHTML + markup;
    }
  }

  function wire() {
    paintButtonIcons();
    el.btnNewChat.addEventListener("click", create);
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
    // The status line's dismiss affordance: clears the line (errors
    // included) so the user can get rid of a stale message.
    if (el.btnDismissMessage) {
      el.btnDismissMessage.addEventListener("click", () => setMessage(""));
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

  return { refresh, ensureLoaded, renderList, renderMessages, open, create, remove, send,
           stop, wire, reconcile: streamModule.reconcile, state };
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

