"use strict";

// Chat view: list of chats (with delete), new chat, and the active chat's
// messages shown oldest-to-newest (oldest at the top of the scroll area,
// newest at the bottom) with a composer to send messages.

// dom.js's keyed renderList, captured at top level: the module's own
// renderList() (the sidebar-list entry point) shadows the global inside
// createChatModule, so the keyed call goes through this alias.
const domRenderList = renderList;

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
      renderContextMeter(payload);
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
      updateListItemTitle(chatId, title);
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
      sortChats();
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
      renderContextMeter(payload.contextUsage || null);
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
  // tool-bubble.js; the chat-specific result summary stays here.

  const SUMMARY_MAX = 120;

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

  // Build the role-label line: the label on the left, and — when the
  // message carries usage — a right-aligned token readout on the same
  // line (goal 55). The line is a flex row so the readout sits flush
  // right without disturbing the label's own styling.
  function buildRoleLine(message, label) {
    const line = document.createElement("div");
    line.className = "chat-message-role-line";
    const role = document.createElement("div");
    role.className = "chat-message-role";
    role.textContent = label;
    line.appendChild(role);
    const readout = buildUsageReadout(message.usage);
    if (readout) line.appendChild(readout);
    return line;
  }

  // Build the per-message token readout from a raw OpenAI-style usage
  // dict: "5.8k in / 67 out", plus a "· 5.8k cached" suffix when the
  // prompt tokens included cached ones. Returns null when usage is
  // absent or malformed (non-numeric counts): never zeros, never
  // garbage — the same discipline as the context meter.
  function buildUsageReadout(usage) {
    if (!usage || typeof usage !== "object") return null;
    const prompt = Number(usage.prompt_tokens);
    const completion = Number(usage.completion_tokens);
    if (!(prompt >= 0) || !(completion >= 0)) return null;
    const details = usage.prompt_tokens_details;
    const cached = details ? Number(details.cached_tokens) : 0;
    const readout = document.createElement("span");
    readout.className = "chat-message-usage";
    let text = formatTokens(prompt) + " in / " + formatTokens(completion)
      + " out";
    if (cached > 0) text += " \u00b7 " + formatTokens(cached) + " cached";
    readout.textContent = text;
    // Exact raw numbers on hover for debugging individual tool calls.
    readout.title = "prompt: " + prompt + ", completion: " + completion
      + ", cached: " + (cached > 0 ? cached : 0);
    return readout;
  }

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
      div = document.createElement("div");
      div.className = "chat-message chat-message-" + message.role;
      const body = document.createElement("pre");
      body.className = "chat-message-body";
      body.textContent = message.content || "";
      div.appendChild(buildRoleLine(message, message.role));
      div.appendChild(body);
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

  // -- context meter (goal 49) -------------------------------------------
  // A compact "Context: 42k / 128k (33%)" readout in the chat header.
  // The meter is hidden whenever usage is unknown (new chat, endpoint
  // that omits usage): never zeros, never "0%".

  // Colour thresholds as a fraction of the context window: neutral
  // below CONTEXT_WARN_AT, amber from there, red from CONTEXT_DANGER_AT.
  const CONTEXT_WARN_AT = 0.7;
  const CONTEXT_DANGER_AT = 0.85;

  // Render the meter from a usage record: {promptTokens, contextWindow,
  // percent} — the shape of both the live `context_usage` event and the
  // `contextUsage` field on the chat record (goal 49 reconciliation).
  // The percent is recomputed from the counts when absent so a record
  // without one still renders correctly.
  function renderContextMeter(usage) {
    const meter = el.chatContextMeter;
    if (!meter) return;
    const prompt = usage && Number(usage.promptTokens);
    const window = usage && Number(usage.contextWindow);
    if (!(prompt > 0) || !(window > 0)) {
      // Unknown usage: hide the meter entirely (no zeros).
      setHidden(meter, true);
      meter.textContent = "";
      meter.classList.remove("warn", "danger");
      return;
    }
    const percent = usage.percent !== undefined && usage.percent !== null
      ? Number(usage.percent)
      : Math.round(prompt * 100 / window);
    meter.textContent = "Context: " + formatTokens(prompt) + " / "
      + formatTokens(window) + " (" + percent + "%)";
    meter.classList.remove("warn", "danger");
    if (percent >= CONTEXT_DANGER_AT * 100) {
      meter.classList.add("danger");
    } else if (percent >= CONTEXT_WARN_AT * 100) {
      meter.classList.add("warn");
    }
    setHidden(meter, false);
  }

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
    renderContextMeter(null);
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

  // -- drag and drop (goal 71) ---------------------------------------------
  // Native HTML5 DnD, mirroring board.js's patterns: draggable items,
  // a module-level in-flight drag record, preventDefault on dragover,
  // and the reorder API fired exactly once on drop (never mid-drag).

  // Sort the catalogue into display order (position, then id) — the
  // server's ORDER BY contract (chats.py list_chats). Chats without a
  // position keep their relative order after the positioned ones.
  function sortChats() {
    state.chats.sort((a, b) => {
      const pa = a.position, pb = b.position;
      if (typeof pa !== "number" && typeof pb !== "number") return 0;
      if (typeof pa !== "number") return 1;
      if (typeof pb !== "number") return -1;
      if (pa !== pb) return pa - pb;
      return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
    });
  }

  function onChatDragStart(event, chatId) {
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
    if (!state.dragging) return;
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

  // Midpoint position between the neighbours of the drop slot, or past
  // the end when dropped below the last chat (mirrors board.js's
  // endPosition). `below` flips the slot when the indicator was on the
  // item's lower half.
  function dropPosition(dragId, li, below) {
    const index = state.chats.findIndex((c) => c.id === dragId);
    const targetId = li ? li.dataset.chatId : null;
    let targetIndex = targetId
      ? state.chats.findIndex((c) => c.id === targetId)
      : state.chats.length;
    if (targetIndex === -1) targetIndex = state.chats.length;
    if (below) targetIndex += 1;
    // Dropping back into the dragged chat's own slot is a no-op: the
    // slot is unchanged when the target is the dragged item itself,
    // or when the slot below it is the dragged item's own slot.
    if (targetIndex === index) return null;
    // The slot below the dragged item is its own slot: dropping there
    // changes nothing. (The harness's fake elements have no identity
    // against the rendered nodes, so compare by chat id.)
    if (targetIndex === index + 1 && targetId === dragId) return null;
    const before = state.chats[targetIndex - 1];
    const after = state.chats[targetIndex];
    if (before && after) return (before.position + after.position) / 2;
    if (after) return after.position - 1;
    if (before) return before.position + 1;
    return 1;
  }

  function onChatDrop(event) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    const drag = state.dragging;
    const li = chatItemFromEvent(event);
    const below = Boolean(li)
      && li.classList.contains("chat-drop-below");
    state.dragging = null;
    clearDropIndicator();
    const position = dropPosition(drag.id, li, below);
    if (position === null) return; // same slot: no API call
    reorderChat(drag.id, position);
  }

  // Fire the reorder exactly once (on drop). On success the dragging tab
  // applies the new position optimistically (goal 77): the `chat_reordered`
  // event is published on the global "chats" channel (goal 78), which the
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
        sortChats();
        renderList();
      }
    } catch (err) {
      await refresh();
      setMessage(err.message, "error");
    }
  }

  // Keyed rendering (dom.js renderList): the list is reconciled by chat
  // id, so a re-render (refresh, opening a chat) updates the existing
  // items in place instead of rebuilding them.
  function renderList() {
    if (state.chats.length === 0) {
      renderEmptyItem(el.chatList, "empty",
        "No chats yet. Click 'New Chat' to start one.");
      return;
    }
    domRenderList(el.chatList, state.chats, (chat) => chat.id,
      (chat) => buildChatItem(chat));
  }

  // One chat list item: the two-line item button plus the Delete button.
  // Built once per chat id; later renders call `update` to mutate the
  // node in place (the click handlers read the id from the node's
  // dataset, so a reused item keeps working).
  function buildChatItem(chat) {
    const li = document.createElement("li");
    li.dataset.chatId = chat.id;
    // Every chat item is draggable (goal 71); the dragstart handler
    // reads the id from the node's dataset, so a reused item keeps
    // working across keyed re-renders.
    li.draggable = true;
    li.addEventListener("dragstart", (event) => {
      onChatDragStart(event, li.dataset.chatId);
    });
    li.addEventListener("dragend", onChatDragEnd);
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const button = document.createElement("button");
    button.type = "button";
    button.className = "item-button";
    // Two-line layout: the name and the date stack in a column inside
    // the item button (name on the first line, date on the second,
    // right-aligned against the Delete button); the Delete button
    // stays a sibling of the button.
    const stack = document.createElement("span");
    stack.className = "chat-item-stack";
    const title = document.createElement("span");
    title.className = "chat-item-title";
    stack.appendChild(title);
    const meta = document.createElement("span");
    meta.className = "meta";
    stack.appendChild(meta);
    button.appendChild(stack);
    button.addEventListener("click", () => open(li.dataset.chatId));
    const del = document.createElement("button");
    del.className = "danger chat-delete";
    del.textContent = "Delete";
    del.addEventListener("click", (event) => {
      if (event && event.stopPropagation) event.stopPropagation();
      remove(li.dataset.chatId);
    });
    li.appendChild(button);
    li.appendChild(del);

    function update(next) {
      li.classList.toggle("selected", next.id === state.selected);
      setItemTitle(button, title, next.title);
      meta.textContent = formatDate(next.updated);
    }

    update(chat);
    return { key: chat.id, node: li, update };
  }

  // Set a chat list item's title text and its native tooltip together.
  // The tooltip lives on the whole item button (not just the title span)
  // so hovering anywhere on the item shows the full name; the text is
  // ellipsised by CSS, so the tooltip is the only way to read long names.
  function setItemTitle(button, titleSpan, title) {
    const text = title || "Chat";
    titleSpan.textContent = text;
    button.title = text;
  }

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

  function chatTitle(id) {
    const chat = state.chats.find((c) => c.id === id);
    return (chat && chat.title) || "Chat";
  }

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
        renderContextMeter(chat.contextUsage || null);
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
    // per-item handlers live on the <li>s built by buildChatItem.
    el.chatList.addEventListener("dragover", onChatDragOver);
    el.chatList.addEventListener("dragleave", onChatDragLeave);
    el.chatList.addEventListener("drop", onChatDrop);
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

