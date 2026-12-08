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
      setMessage("Repeated tool call detected: " + (payload.command || "unknown"));
    });
    stream.subscribe("duplicate_blocked", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      setMessage("Duplicate tool call blocked: " + (payload.command || "unknown"));
    });
    for (const type of ["turn_completed", "turn_cancelled", "turn_error"]) {
      stream.subscribe(type, (payload) => {
        if (!state.selected || payload.chatId !== state.selected) return;
        setTurnRunning(false);
        if (type === "turn_error") {
          setMessage(payload.error || "The turn failed.", true);
        } else if (type === "turn_cancelled") {
          setMessage("Turn stopped.");
        }
        refresh();
      });
    }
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

  // Append one message to the thread, skipping seqs already rendered.
  function appendMessage(message) {
    if (message.seq !== undefined) {
      if (state.seenSeqs.has(message.seq)) return;
      state.seenSeqs.add(message.seq);
    }
    const div = document.createElement("div");
    div.className = "chat-message chat-message-" + message.role;
    const role = document.createElement("div");
    role.className = "chat-message-role";
    role.textContent = message.role;
    const body = document.createElement("pre");
    body.className = "chat-message-body";
    body.textContent = message.content || "";
    div.appendChild(role);
    div.appendChild(body);
    el.chatMessages.appendChild(div);
    scrollToBottom();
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
    if (state.selected) {
      setPanelVisible(true);
      return;
    }
    setPanelVisible(false);
    state.seenSeqs.clear();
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
  function renderMessages(messages) {
    el.chatMessages.innerHTML = "";
    state.seenSeqs.clear();
    for (const message of messages) {
      appendMessage(message);
    }
    scrollToBottom();
  }

  function scrollToBottom() {
    el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
  }

  function setMessage(text, isError) {
    el.chatMessage.textContent = text;
    el.chatMessage.classList.toggle("error", Boolean(isError));
  }

  async function open(id) {
    try {
      const chat = await api.getChat(id);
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
      setMessage(err.message, true);
    }
  }

  async function create() {
    try {
      const chat = await api.createChat("New Chat");
      await refresh();
      await open(chat.id);
    } catch (err) {
      setMessage(err.message, true);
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
      setMessage(err.message, true);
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
      setMessage(err.message, true);
    }
  }

  // Ask the server to cancel the running turn at its next step boundary.
  async function stop() {
    if (!state.selected || !state.turnRunning) return;
    try {
      await api.stopChatTurn(state.selected);
    } catch (err) {
      setMessage(err.message, true);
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
