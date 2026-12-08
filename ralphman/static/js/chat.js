"use strict";

// Chat view: list of chats (with delete), new chat, and the active chat's
// messages shown oldest-to-newest (oldest at the top of the scroll area,
// newest at the bottom) with a composer to send messages.

function createChatModule(deps) {
  const { api, el, confirm: confirmFn } = deps;

  const state = {
    chats: [],
    selected: null,   // id of the currently open chat (null = none)
    sending: false,
  };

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
  // of the scroll area, the newest at the bottom.
  function renderMessages(messages) {
    el.chatMessages.innerHTML = "";
    for (const message of messages) {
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

  async function send() {
    if (!state.selected || state.sending) return;
    const text = el.chatInput.value.trim();
    if (!text) return;
    state.sending = true;
    el.chatInput.value = "";
    setMessage("");
    try {
      const chat = await api.sendChatMessage(state.selected, text);
      renderMessages(chat.messages);
    } catch (err) {
      setMessage(err.message, true);
    } finally {
      state.sending = false;
    }
    await refresh();
  }

  function wire() {
    document.getElementById("btn-new-chat").addEventListener("click", create);
    document.getElementById("btn-delete-chat").addEventListener("click", () => {
      if (state.selected) remove(state.selected);
    });
    document.getElementById("btn-send-chat").addEventListener("click", send);
    el.chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        send();
      }
    });
  }

  return { refresh, renderList, renderMessages, open, create, remove, send, wire, state };
}
