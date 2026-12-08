"use strict";

// Chat view: list of chats (with delete), new chat, and the active chat's
// messages shown oldest-to-newest (oldest at the top of the scroll area,
// newest at the bottom) with a composer to send messages.

function createChatModule(deps) {
  const { api, el, confirm: confirmFn, stream } = deps;

  const state = {
    chats: [],
    selected: null,   // id of the currently open chat (null = none)
    turnRunning: false, // a turn is running for the selected chat
    seenSeqs: new Set(), // seqs already rendered, for dedupe on replay
    // Per-chat expansion state for collapsible tool bubbles, keyed by
    // message seq. A full re-render (reconnect refetch) restores the
    // bubbles the user had expanded; opening a different chat starts
    // fresh (all collapsed) because the set is cleared on chat switch.
    expandedSeqs: new Set(),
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
    });
  }

  function setTurnRunning(running) {
    state.turnRunning = running;
    if (el.btnStopChat) {
      el.btnStopChat.toggleAttribute("hidden", !running);
    }
    if (el.btnSendChat) {
      el.btnSendChat.disabled = running;
    }
  }

  // -- tool-call / tool-result bubbles ------------------------------------
  // Tool activity stays visible but collapsed by default: each bubble
  // shows a one-line summary with a toggle to reveal the full payload.

  const SUMMARY_MAX = 120;

  function truncate(text, max) {
    text = String(text).replace(/\s+/g, " ").trim();
    return text.length > max ? text.slice(0, max - 1) + "\u2026" : text;
  }

  // Short argument hint for a tool call: the command for run_command,
  // the path for file tools, otherwise a compact JSON of the arguments.
  function toolCallHint(name, args) {
    if (!args || typeof args !== "object") return "";
    if (name === "run_command" && typeof args.command === "string") {
      return args.command;
    }
    for (const key of ["path", "file_path", "filename"]) {
      if (typeof args[key] === "string") return args[key];
    }
    try {
      return JSON.stringify(args);
    } catch (err) {
      return "";
    }
  }

  // One collapsed line per tool call: "\ud83d\udd27 name \u2014 hint".
  function toolCallSummary(call) {
    const fn = call.function || {};
    const name = fn.name || "tool";
    let args = fn.arguments;
    if (typeof args === "string") {
      try { args = JSON.parse(args); } catch (err) { /* keep raw */ }
    }
    const hint = toolCallHint(name, args);
    return "\ud83d\udd27 " + name + (hint ? " \u2014 " + truncate(hint, SUMMARY_MAX) : "");
  }

  // Full payload shown when a tool-call bubble is expanded.
  function toolCallDetail(call) {
    const fn = call.function || {};
    let args = fn.arguments;
    if (typeof args === "string") {
      try { args = JSON.stringify(JSON.parse(args), null, 2); } catch (err) { /* raw */ }
    } else if (args !== undefined && args !== null) {
      try { args = JSON.stringify(args, null, 2); } catch (err) { /* raw */ }
    }
    return "tool_call: " + (fn.name || "tool") + "\n" + (args || "");
  }

  // One-line summary for a tool result: first line of the output, with a
  // line count when the result spans multiple lines.
  function toolResultSummary(content) {
    const text = String(content || "");
    const lines = text.split("\n");
    let summary = truncate(lines[0] || "(empty result)", SUMMARY_MAX);
    if (lines.length > 1) {
      summary += " (" + lines.length + " lines)";
    }
    return "\u2713 " + summary;
  }

  // Build a collapsed bubble: a summary line plus a hidden full payload.
  // Clicking the bubble (or pressing Enter/Space on it) toggles the
  // payload. The summary is a real <button> so it is keyboard-accessible.
  // roleLabel is optional: pass null to omit the role label (used for
  // tool-call bubbles nested inside an assistant wrapper that already
  // carries the role label).
  function buildCollapsibleBubble(message, roleLabel, summaryText, detailText) {
    // Restore the user's expansion state for this message (if any) so a
    // full re-render (e.g. the reconnect refetch) does not collapse
    // bubbles the user had opened.
    const expanded = message.seq !== undefined
      && state.expandedSeqs.has(message.seq);
    const div = document.createElement("div");
    div.className = "chat-message chat-message-" + message.role
      + " chat-message-collapsible chat-message-collapsible-"
      + message.role;
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "chat-message-summary";
    toggle.textContent = summaryText;
    const body = document.createElement("pre");
    body.className = "chat-message-body chat-message-detail";
    body.textContent = detailText;
    body.hidden = !expanded;
    const expand = () => {
      body.hidden = !body.hidden;
      toggle.setAttribute("aria-expanded", body.hidden ? "false" : "true");
      // Track the expansion per message seq so a full re-render can
      // restore it. Messages without a seq cannot be tracked.
      if (message.seq !== undefined) {
        if (body.hidden) state.expandedSeqs.delete(message.seq);
        else state.expandedSeqs.add(message.seq);
      }
    };
    toggle.addEventListener("click", expand);
    div.addEventListener("click", (event) => {
      // The summary button handles its own click; ignore bubbled clicks
      // from it so the toggle does not fire twice.
      if (event.target === toggle) return;
      expand();
    });
    toggle.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        expand();
      }
    });
    toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
    if (roleLabel) {
      const role = document.createElement("div");
      role.className = "chat-message-role";
      role.textContent = roleLabel;
      div.appendChild(role);
    }
    div.appendChild(toggle);
    div.appendChild(body);
    return div;
  }

  // Append one message to the thread, skipping seqs already rendered.
  function appendMessage(message) {
    if (message.seq !== undefined) {
      if (state.seenSeqs.has(message.seq)) return;
      state.seenSeqs.add(message.seq);
    }
    let div;
    if (message.role === "assistant" && Array.isArray(message.tool_calls)
        && message.tool_calls.length > 0) {
      // Assistant message carrying tool calls: the wrapper carries the
      // role label; prose (if any) renders above one collapsed summary
      // line per call. The inner bubbles get no role label of their own
      // so the label is not repeated once per tool call.
      div = document.createElement("div");
      div.className = "chat-message chat-message-assistant";
      if (message.content) {
        const body = document.createElement("pre");
        body.className = "chat-message-body";
        body.textContent = message.content;
        div.appendChild(body);
      }
      for (const call of message.tool_calls) {
        div.appendChild(buildCollapsibleBubble(
          message, null, toolCallSummary(call), toolCallDetail(call)));
      }
      const role = document.createElement("div");
      role.className = "chat-message-role";
      role.textContent = message.role;
      div.insertBefore(role, div.children[0]);
    } else if (message.role === "tool") {
      div = buildCollapsibleBubble(
        message, "tool result", toolResultSummary(message.content),
        message.content || "");
    } else {
      div = document.createElement("div");
      div.className = "chat-message chat-message-" + message.role;
      const role = document.createElement("div");
      role.className = "chat-message-role";
      role.textContent = message.role;
      const body = document.createElement("pre");
      body.className = "chat-message-body";
      body.textContent = message.content || "";
      div.appendChild(role);
      div.appendChild(body);
    }
    // Stick-to-bottom: decide whether to follow *before* appending. The
    // new message's own height would otherwise push the distance-from-
    // bottom past the threshold and unpin a view that was already at the
    // bottom. Scrolling up to read history during a streaming turn must
    // not be interrupted.
    const stick = isAtBottom();
    el.chatMessages.appendChild(div);
    if (stick) scrollToBottom();
  }

  // Show either the "Select a chat" empty state or the open chat thread.
  function setPanelVisible(visible) {
    el.chatEmpty.toggleAttribute("hidden", visible);
    el.chatThread.toggleAttribute("hidden", !visible);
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
    state.seenSeqs.clear();
    state.expandedSeqs.clear();
    if (stream) stream.attach(null);
    setTurnRunning(false);
    el.chatTitle.textContent = "Chat";
    el.chatMessages.innerHTML = "";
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
  }

  function renderList() {
    el.chatList.innerHTML = "";
    if (state.chats.length === 0) {
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No chats yet. Click 'New Chat' to start one.";
      el.chatList.appendChild(li);
      return;
    }
    for (const chat of state.chats) {
      const li = document.createElement("li");
      if (chat.id === state.selected) li.classList.add("selected");
      // A real <button> inside the <li> keeps the item keyboard-focusable
      // and activatable with Enter/Space (native button behavior).
      const button = document.createElement("button");
      button.type = "button";
      button.className = "item-button";
      const title = document.createElement("span");
      title.className = "chat-item-title";
      title.textContent = chat.title || "Chat";
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = formatDate(chat.updated);
      button.appendChild(title);
      button.appendChild(meta);
      button.addEventListener("click", () => open(chat.id));
      const del = document.createElement("button");
      del.className = "danger chat-delete";
      del.textContent = "Delete";
      del.addEventListener("click", (event) => {
        if (event && event.stopPropagation) event.stopPropagation();
        remove(chat.id);
      });
      li.appendChild(button);
      li.appendChild(del);
      el.chatList.appendChild(li);
    }
  }

  function chatTitle(id) {
    const chat = state.chats.find((c) => c.id === id);
    return (chat && chat.title) || "Chat";
  }

  function formatDate(epochSeconds) {
    if (!epochSeconds) return "";
    const date = new Date(epochSeconds * 1000);
    return date.toLocaleDateString() + " " + date.toLocaleTimeString();
  }

  // Render messages oldest-to-newest: the first message ends up at the top
  // of the scroll area, the newest at the bottom. Resets the seen-seq set
  // so a full re-render (open, reconnect refetch) starts fresh.
  // Full re-render (open a chat, reconnect refetch): always lands at the
  // bottom, regardless of where the scroll position was before.
  function renderMessages(messages) {
    el.chatMessages.innerHTML = "";
    state.seenSeqs.clear();
    for (const message of messages) {
      appendMessage(message);
    }
    scrollToBottom();
  }

  // Distance (px) from the bottom that still counts as "at the bottom",
  // so sub-pixel rounding or a small scrollbar nudge does not unpin the
  // view while new messages stream in.
  const BOTTOM_THRESHOLD = 40;

  function isAtBottom() {
    const node = el.chatMessages;
    return node.scrollHeight - node.scrollTop - node.clientHeight
      <= BOTTOM_THRESHOLD;
  }

  function scrollToBottom() {
    el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
  }

  // The message line can carry a severity class ("error", "warning") so
  // duplicate-ladder lines stand out from plain informational text. The
  // class is always reset first, so a subsequent setMessage() call can
  // never leave a stale severity class behind.
  function setMessage(text, severity) {
    el.chatMessage.textContent = text;
    el.chatMessage.classList.remove("error", "warning");
    if (severity === "error" || severity === "warning") {
      el.chatMessage.classList.add(severity);
    }
  }

  async function open(id) {
    try {
      const chat = await api.getChat(id);
      // Opening a chat (even the same one again) starts with all tool
      // bubbles collapsed: expansion state never leaks across opens.
      state.expandedSeqs.clear();
      state.selected = id;
      el.chatTitle.textContent = chat.title || "Chat";
      renderMessages(chat.messages);
      setMessage("");
      // Attach the shared event stream to the newly opened chat and reset
      // the turn UI: the server is the source of truth for whether a turn
      // is running (a turn_started event will re-show the Stop button).
      if (stream) stream.attach(id);
      setTurnRunning(false);
      syncPanels();
      renderList();
    } catch (err) {
      setMessage(err.message, "error");
    }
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
    const ok = await confirmFn("Delete this chat?\n\"" + chatTitle(id) + "\" will be removed permanently.");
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
    document.getElementById("btn-new-chat").addEventListener("click", create);
    document.getElementById("btn-delete-chat").addEventListener("click", () => {
      if (state.selected) remove(state.selected);
    });
    document.getElementById("btn-send-chat").addEventListener("click", send);
    if (el.btnStopChat) {
      el.btnStopChat.addEventListener("click", stop);
    }
    el.chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        send();
      }
    });
    wireStream();
  }

  return { refresh, renderList, renderMessages, open, create, remove, send, stop, wire, state };
}
