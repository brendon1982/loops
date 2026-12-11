"use strict";

// Chat view: list of chats (with delete), new chat, and the active chat's
// messages shown oldest-to-newest (oldest at the top of the scroll area,
// newest at the bottom) with a composer to send messages.

function createChatModule(deps) {
  const { api, confirm: confirmFn, stream } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    chatList: byId("chat-list"),
    chatEmpty: byId("chat-empty"),
    chatThread: byId("chat-thread"),
    chatTitle: byId("chat-title"),
    chatContextMeter: byId("chat-context-meter"),
    chatMessages: byId("chat-messages"),
    chatInput: byId("chat-input"),
    chatMessage: byId("chat-message"),
    btnNewChat: byId("btn-new-chat"),
    btnSendChat: byId("btn-send-chat"),
    btnDeleteChat: byId("btn-delete-chat"),
    btnStopChat: byId("btn-stop-chat"),
  };

  const state = {
    chats: [],
    selected: null,   // id of the currently open chat (null = none)
    turnRunning: false, // a turn is running for the selected chat
    // Seqs already rendered, for dedupe on replay (dom.js).
    seqTracker: createSeqTracker(),
    // Per-chat expansion state for collapsible tool bubbles, keyed by
    // message seq. A full re-render (reconnect refetch) restores the
    // bubbles the user had expanded; opening a different chat starts
    // fresh (all collapsed) because the set is cleared on chat switch.
    expandedSeqs: new Set(),
    // { id } while a chat-list drag is in flight (goal 71). The chat
    // list has no columns, so no `from` field is needed (board.js's
    // state.dragging carries one because cards move between columns).
    dragging: null,
  };

  // -- event-stream wiring ------------------------------------------------
  // The stream is attached to the selected chat; every `message` event is
  // appended (deduped by seq) and the turn lifecycle events drive the
  // thinking indicator and the Stop button.

  function wireStream() {
    if (!stream) return;
    stream.subscribe("message", (message) => {
      if (!state.selected || message.chatId !== state.selected) return;
      appendMessage(message);
    });
    stream.subscribe("turn_started", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      setTurnRunning(true);
    });
    // Duplicate-ladder events: show a system-style line so the user can
    // see why the turn stalled on repeated tool calls.
    stream.subscribe("duplicate_warning", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      setMessage("Repeated tool call detected: " + (payload.command || "unknown"), "warning");
    });
    stream.subscribe("duplicate_blocked", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      setMessage("Duplicate tool call blocked: " + (payload.command || "unknown"), "error");
    });
    for (const type of ["turn_completed", "turn_cancelled", "turn_error"]) {
      stream.subscribe(type, (payload) => {
        if (!state.selected || payload.chatId !== state.selected) return;
        setTurnRunning(false);
        if (type === "turn_error") {
          // Errors stay visible until the next user action.
          setMessage(payload.error || "The turn failed.", "error");
        } else if (type === "turn_cancelled") {
          // The cancellation line is informational: clear it after a
          // short delay so the user sees it briefly, then the composer
          // line goes back to empty.
          setMessage("Turn stopped.");
          setTimeout(() => {
            if (state.selected === payload.chatId && !state.turnRunning) {
              setMessage("");
            }
          }, 3000);
        } else {
          // turn_completed: the turn is done, so the "Thinking..."
          // indicator is cleared.
          setMessage("");
        }
        refresh();
      });
    }
    // Context meter (goal 49): the engine publishes the token usage of
    // every model call as `context_usage`. Update the header meter in
    // place (same discipline as the chat_updated rename handling: no
    // full re-render, no scroll jump). Events for other chats are
    // ignored; the meter is hidden until usage is known.
    stream.subscribe("context_usage", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      renderContextMeter(el.chatContextMeter, payload);
    });
    // Rename propagation: the server renamed this chat (auto-classifier
    // or the chat_rename tool) and published the new title. Update the
    // list item in place (no full re-render: no flicker, no scroll jump)
    // and, when it is the open chat, the header title too.
    stream.subscribe("chat_updated", (payload) => {
      const chatId = payload.chatId;
      const title = payload.title;
      if (!chatId || !title) return;
      const chat = state.chats.find((c) => c.id === chatId);
      if (chat) chat.title = title;
      list.updateListItemTitle(chatId, title);
      if (state.selected === chatId) {
        el.chatTitle.textContent = title;
      }
    });
    // Reorder propagation (goal 71): another tab/window moved this chat.
    // Re-sort the local catalogue by position and re-render so the list
    // reconciles without a full refetch (same in-place discipline as the
    // chat_updated rename handling, but the order itself changed).
    stream.subscribe("chat_reordered", (payload) => {
      const chatId = payload.chatId;
      const position = payload.position;
      if (!chatId || typeof position !== "number") return;
      const chat = state.chats.find((c) => c.id === chatId);
      if (!chat) return;
      chat.position = position;
      sortChats(state.chats);
      renderList();
    });
    // Reconnect reconciliation: the stream refetched the chat after an
    // SSE (re)connect. Re-render the messages (deduped by seq) and
    // reconcile the turn UI against the server's authoritative state, so
    // a terminal event missed while the connection was down cannot wedge
    // the "Thinking..." indicator forever.
    stream.subscribe("reconnect", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      renderMessages(payload.messages || []);
      setTurnRunning(Boolean(payload.turnRunning));
      if (!payload.turnRunning) setMessage("");
      // Reconcile the context meter from the refetched record (goal 49):
      // without this the meter keeps its stale value until the user
      // switches chats and back. Same discipline as the chat-open path;
      // live `context_usage` events override it afterwards.
      renderContextMeter(el.chatContextMeter, payload.contextUsage || null);
    });

    // Safety net for missed terminal events: the server's event bus drops
    // slow subscribers (queue overflow), and the SSE connection stays open
    // through the drop, so a missed turn_completed would otherwise wedge
    // the composer forever. Reconcile against the server's authoritative
    // state periodically while a turn may be running, and again whenever
    // the tab regains focus.
    window.addEventListener("focus", reconcile);
    window.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") reconcile();
    });
    setInterval(reconcile, RECONCILE_INTERVAL_MS);
  }

  // How often the turnRunning safety net polls the server while a turn
  // may be running (see wireStream).
  const RECONCILE_INTERVAL_MS = 12000;

  // Safety net: ask the server for the selected chat's authoritative
  // state and reconcile the turn UI. If the server says no turn is
  // running but the UI thinks one is (a terminal event was missed, e.g.
  // dropped by the server's event bus), clear the thinking indicator and
  // re-enable Send. The refetch doubles as a message reconciliation, so
  // it reuses the "reconnect" path (renderMessages dedupes by seq).
  async function reconcile() {
    if (!state.selected || !state.turnRunning) return;
    const id = state.selected;
    let chat;
    try {
      chat = await api.getChat(id);
    } catch (err) {
      return; // transient failure: the next cycle retries
    }
    // The user may have switched chats (or deleted this one) while the
    // request was in flight.
    if (state.selected !== id) return;
    if (chat.turnRunning) return;
    renderMessages(chat.messages || []);
    setTurnRunning(false);
    setMessage("");
  }

  function setTurnRunning(running) {
    state.turnRunning = running;
    if (el.btnStopChat) {
      setHidden(el.btnStopChat, !running);
    }
    if (el.btnSendChat) {
      el.btnSendChat.disabled = running;
    }
  }

  // -- tool-call / tool-result bubbles ------------------------------------
  // Tool activity stays visible but collapsed by default: each bubble is
  // a <tool-bubble> custom element (static/js/tool-bubble.js) showing a
  // one-line summary with a toggle to reveal the full payload. The
  // shared formatting helpers (toolCallSummary, toolCallDetail) live in
  // tool-bubble.js; the chat-specific result summary (toolResultSummary)
  // lives in chat-helpers.js.

  // Build a collapsed bubble: a <tool-bubble> element inside a wrapper
  // div that carries the view's bubble chrome. roleLabel is optional:
  // pass null to omit the role label (used for tool-call bubbles nested
  // inside an assistant wrapper that already carries the role label).
  function buildCollapsibleBubble(message, roleLabel, summaryText, detailText) {
    const div = document.createElement("div");
    div.className = "chat-message chat-message-" + message.role
      + " chat-message-collapsible chat-message-collapsible-"
      + message.role;
    if (roleLabel) {
      // Tool messages never carry usage, so the readout is a no-op
      // here; buildRoleLine keeps the role line consistent anyway.
      div.appendChild(buildRoleLine(message, roleLabel));
    }
    // Append first, then configure via the appendChild return value: the
    // browser upgrades the element on insertion, and the returned node is
    // the upgraded one, so the property writes land on the live element.
    const bubble = div.appendChild(document.createElement("tool-bubble"));
    bubble.summary = summaryText;
    bubble.detail = detailText;
    // Restore the user's expansion state for this message (if any) so a
    // full re-render (e.g. the reconnect refetch) does not collapse
    // bubbles the user had opened.
    if (message.seq !== undefined && state.expandedSeqs.has(message.seq)) {
      bubble.expanded = true;
    }
    // Track the expansion per message seq so a full re-render can
    // restore it. The element dispatches "toggle" on every change;
    // messages without a seq cannot be tracked.
    if (message.seq !== undefined) {
      bubble.addEventListener("toggle", () => {
        if (bubble.expanded) state.expandedSeqs.add(message.seq);
        else state.expandedSeqs.delete(message.seq);
      });
    }
    return div;
  }

  // Build the message body element. Assistant prose is rendered as
  // Markdown: renderMarkdown() (markdown.js) parses with marked and
  // sanitizes with DOMPurify, so assigning its output to innerHTML is
  // the sanctioned path — raw message.content must never reach
  // innerHTML directly. User messages stay plain text (the user types
  // what they mean; no Markdown interpretation). Tool results, tool
  // calls and the compacted marker keep their plain-text rendering
  // elsewhere in appendMessage().
  function buildMessageBody(message) {
    if (message.role === "assistant") {
      const div = h("div", { class: "chat-message-body chat-message-markdown" });
      div.innerHTML = renderMarkdown(message.content || "");
      return div;
    }
    return textNode("chat-message-body", message.content || "");
  }

  // buildRoleLine / buildUsageReadout live in chat-helpers.js (loaded
  // before this file).

  // Append one message to the thread, skipping seqs already rendered.
  function appendMessage(message) {
    if (!state.seqTracker.shouldProcess(message)) return;
    let div;
    if (message.role === "assistant" && Array.isArray(message.tool_calls)
        && message.tool_calls.length > 0) {
      // Assistant message carrying tool calls: the wrapper carries the
      // role label; prose (if any) renders above one collapsed summary
      // line per call. The inner bubbles get no role label of their own
      // so the label is not repeated once per tool call.
      div = h("div", { class: "chat-message chat-message-assistant" });
      if (message.content) {
        div.appendChild(buildMessageBody(message));
      }
      for (const call of message.tool_calls) {
        div.appendChild(buildCollapsibleBubble(
          message, null, toolCallSummary(call), toolCallDetail(call)));
      }
      div.insertBefore(buildRoleLine(message, message.role),
        div.children[0]);
    } else if (message.role === "tool") {
      div = buildCollapsibleBubble(
        message, "tool result", toolResultSummary(message.content),
        message.content || "");
      if (message.compacted) {
        // Goal F3: this result was stripped from the API view (the
        // model sees a summary instead). The transcript stays whole;
        // a one-line marker tells the user why.
        div.classList.add("chat-message-compacted");
        const marker = document.createElement("div");
        marker.className = "chat-message-compacted-marker";
        marker.textContent = "compacted";
        div.appendChild(marker);
      }
    } else {
      div = h("div", { class: "chat-message chat-message-" + message.role },
        buildRoleLine(message, message.role),
        buildMessageBody(message));
    }
    // Stick-to-bottom: decide whether to follow *before* appending. The
    // new message's own height would otherwise push the distance-from-
    // bottom past the threshold and unpin a view that was already at the
    // bottom. Scrolling up to read history during a streaming turn must
    // not be interrupted.
    const stick = isAtBottom(el.chatMessages);
    el.chatMessages.appendChild(div);
    if (stick) scrollBottom(el.chatMessages);
  }

  // The context meter (goal 49) is rendered by renderContextMeter in
  // chat-helpers.js (loaded before this file).

  // Show either the "Select a chat" empty state or the open chat thread.
  function setPanelVisible(visible) {
    setHidden(el.chatEmpty, visible);
    setHidden(el.chatThread, !visible);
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
    // No chat selected: attach the single EventSource to the global
    // "chats" channel (goal 78) so chat_reordered events from other
    // tabs still reach the list. attach(null) would leave the stream
    // closed and the list deaf to reorders.
    if (stream) stream.attachChannel("chats");
    setTurnRunning(false);
    el.chatTitle.textContent = "Chat";
    renderContextMeter(el.chatContextMeter, null);
    clear(el.chatMessages);
    setMessage("");
  }

  async function refresh() {
    const data = await api.listChats();
    state.chats = data.chats;
    // The selected chat may have been deleted elsewhere; drop the selection.
    if (state.selected && !state.chats.some((c) => c.id === state.selected)) {
      state.selected = null;
    }
    renderList();
    syncPanels();
    // Re-attach the shared event stream to the selected chat. The chat
    // view becomes active via nav.onShow("chat"), which calls refresh();
    // a board interaction may have replaced the single EventSource with a
    // board channel stream, and without this re-attach the chat would
    // stay deaf to its events until the user switched chats and back.
    // attach() is a no-op when the chat stream is already live. With no
    // chat selected, syncPanels() has already attached the global
    // "chats" channel (goal 78), so nothing to do here.
    if (stream && state.selected) stream.attach(state.selected);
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

  // Keyed rendering (dom.js renderList): the list is reconciled by chat
  // id, so a re-render (refresh, opening a chat) updates the existing
  // items in place instead of rebuilding them. The implementation
  // lives in chat-list.js.
  function renderList() {
    list.renderList();
  }

  // chatTitle lives in chat-helpers.js (loaded before this file).

  // formatDate and truncate live in format.js (loaded before this file).

  // Render messages oldest-to-newest: the first message ends up at the top
  // of the scroll area, the newest at the bottom. Resets the seen-seq set
  // so a full re-render (open, reconnect refetch) starts fresh.
  // Full re-render (open a chat, reconnect refetch): always lands at the
  // bottom, regardless of where the scroll position was before.
  function renderMessages(messages) {
    clear(el.chatMessages);
    state.seqTracker.reset();
    for (const message of messages) {
      appendMessage(message);
    }
    scrollBottom(el.chatMessages);
  }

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
        state.selected = id;
        el.chatTitle.textContent = chat.title || "Chat";
        // Reconcile the context meter from the refetched record (goal 49):
        // the server carries the latest stored usage plus the configured
        // window, so the meter is correct after a refresh or reconnect.
        // Live `context_usage` events override it afterwards.
        renderContextMeter(el.chatContextMeter, chat.contextUsage || null);
        renderMessages(chat.messages);
        setMessage("");
        // Attach the shared event stream to the newly opened chat and reset
        // the turn UI: the server is the source of truth for whether a turn
        // is running (a turn_started event will re-show the Stop button).
        if (stream) stream.attach(id);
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
      await refresh();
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
      if (state.selected === id) {
        state.selected = null;
      }
      await refresh();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Send a message: the POST returns 202 immediately; the turn runs on a
  // worker thread and its messages arrive as `message` events on the
  // stream. A thinking indicator shows while the turn runs.
  async function send() {
    if (!state.selected || state.turnRunning) return;
    const text = el.chatInput.value.trim();
    if (!text) return;
    setMessage("");
    try {
      await api.sendChatMessage(state.selected, text);
      el.chatInput.value = "";
      setTurnRunning(true);
      setMessage("Thinking...");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Ask the server to cancel the running turn at its next step boundary.
  async function stop() {
    if (!state.selected || !state.turnRunning) return;
    try {
      await api.stopChatTurn(state.selected);
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function wire() {
    el.btnNewChat.addEventListener("click", create);
    el.btnDeleteChat.addEventListener("click", () => {
      if (state.selected) remove(state.selected);
    });
    el.btnSendChat.addEventListener("click", send);
    if (el.btnStopChat) {
      el.btnStopChat.addEventListener("click", stop);
    }
    el.chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        send();
      }
    });
    // Drag-and-drop wiring (goal 71): the list is the drop target; the
    // per-item handlers live on the <li>s built by chat-list.js.
    list.wireList();
    wireStream();
  }

  return { refresh, renderList, renderMessages, open, create, remove, send,
           stop, wire, reconcile, state };
}

// Registration (registry.js): the chat view refreshes when navigated to
// (and once at boot); it is never refreshed on a timer.
registerView("chat", createChatModule, {
  viewId: "chat-view",
  refresh: (mod) => mod.refresh(),
  onShow: (mod) => mod.refresh(),
});

