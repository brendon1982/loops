"use strict";

// The chat view's commands: open, create, remove, send, stop and
// cancelWatch. Extracted from chat.js so the shell keeps the module
// state, the UI-state toggles, panel sync and the wiring. Loaded before
// chat.js in foot.html / tests/load.js; it exposes a
// createChatActionsModule(deps) factory like the other chat group
// modules (chat-helpers.js carries the pure builders and deliberately
// excludes closure state — these commands carry it).
//
// Closure dependencies are explicit (createChatActionsModule(deps)):
//   el, state  — the shell's element map and chat state object
//                (state.chats / state.selected), read by reference.
//   api        — the chat API client (same object chat.js uses).
//   confirmFn  — the in-app confirmation dialogue (chat.js's deps).
//   stream     — the event-stream client; attach/close calls for the
//                selected chat's channel.
//   callbacks  — the shell functions the commands drive:
//                showThinking / hideThinking / setTurnThinkingMode
//                (the thinking-placeholder API, chat-thinking.js),
//                renderMessages, setTurnRunning,
//                setWatchPending, setStopFlagged, syncPanels,
//                showThread (show the thread panel before the open
//                path pins the transcript — a bottom-pin on a hidden
//                scroll container is a silent no-op), renderList,
//                applyChatRecord, dropLocalChat,
//                closePreviousChatStream, resetWindowing (the
//                transcript/window bookkeeping reset on chat open),
//                clearComposerTray (attachments + queued strip),
//                applyPromotion (chat-status.js: the local status
//                promotion the send path drives when it sends into a
//                non-live chat — see send() below).

function createChatActionsModule(deps) {
  const { el, state, api, confirm: confirmFn, stream, callbacks } = deps;

  // Late-wired seam for the stream module's reconcile safety net
  // (chat-stream.js): chat.js constructs the stream module after this
  // one, so it assigns the function here. Consumed by stop() only.
  let reconcile = deps.reconcile || null;
  function setReconcile(fn) { reconcile = fn; }

  // Open one chat: fetch it, then apply the record (dom.js loadGuarded).
  // The stale guard covers the user switching chats while the request is
  // in flight; on failure the error surfaces as an error toast via the
  // onError callback (the caller owns the error display).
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
        // The placeholder's mode is seeded FROM THE FETCHED RECORD
        // (``turnMode``): a chat opened mid-turn shows the CURRENT
        // mode (a long tool call would otherwise show "Thinking..."
        // until the next phase transition). The previous chat's mode
        // can never flash here: the value comes from the newly
        // fetched record, not the retained module state. The seed
        // does NOT show the placeholder (setTurnThinkingMode with no
        // node only records the mode) — if a turn runs on this chat,
        // the record's turnRunning restore below (or its own
        // turn_started / turn_status events) drives visibility.
        callbacks.setTurnThinkingMode(chat.turnMode || STATUS_MODE_DEFAULT);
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
        // Show the thread BEFORE rendering: a bottom-pin applied to a
        // hidden scroll container is a silent no-op (a display:none
        // subtree cannot scroll), so the very first open on a fresh
        // page load — when the thread starts hidden behind the "Select
        // a chat" empty state — would otherwise land the view at the
        // TOP of the loaded window. Show the thread, then pin.
        callbacks.showThread();
        callbacks.renderMessages(chat.messages);
        // Watch parking: the server computes watchPending from the persisted
        // history (dangling watch call); mirror it into the composer UI.
        callbacks.setWatchPending(chat.watchPending);
        // The durable chat-level stop flag (Stop button state).
        callbacks.setStopFlagged(chat.stopFlagged);
        // Attachments never leak across chats: opening a chat starts
        // with an empty pending tray.
        callbacks.clearComposerTray();
        // The queue strip renders the fetched record's queued list
        // (the server populates `queued` in getChat).
        callbacks.setQueued(chat.queued || []);
        // Attach the chat:<id> stream for the newly opened chat and
        // restore the turn UI from the fetched record: the server is the
        // source of truth for whether a turn is running (`turnRunning` on
        // the record), and a turn already running when the chat is opened
        // never re-fires turn_started — the record is the only delivery.
        // The previous chat's stream is closed first: the
        // registry keys every attachment independently and never closes
        // one on another's attach, so every visited chat would keep its
        // own EventSource until the browser's per-origin connection cap
        // stalls the page. The key being attached is never closed.
        if (stream) {
          callbacks.closePreviousChatStream(prev, id);
          stream.attach(id);
        }
        const running = Boolean(chat.turnRunning);
        callbacks.setTurnRunning(running);
        if (running) {
          callbacks.showThinking();
        } else {
          callbacks.hideThinking();
        }
        callbacks.syncPanels();
        callbacks.renderList();
      },
      () => state.selected !== prev && state.selected !== id,
      (err) => toast(err.message, "error"));
  }

  async function create() {
    try {
      const chat = await api.createChat("New Chat");
      // Optimistic in-place insert: this tab created the record and knows
      // it, so no refetch. The server's chat_created event is idempotent
      // against this local apply.
      callbacks.applyChatRecord(chat);
      await open(chat.id);
    } catch (err) {
      toast(err.message, "error");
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
      callbacks.dropLocalChat(id);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // Send a message: the POST returns 202 immediately; the turn runs on a
  // worker thread and its messages arrive as `message` events on the
  // stream. A thinking indicator shows while the turn runs. While a
  // turn is running — or while the chat is parked on a watch — the
  // same POST enqueues on the server (the queue is drained when the
  // chat is free again): the composer clears, the strip updates and
  // the message joins the queue instead of the transcript.
  // Attachments ride the queue like text and are shown as a small
  // indicator on the strip row; the dispatched turn carries them.
  async function send() {
    if (!state.selected) return;
    const text = el.chatInput.value.trim();
    // A send carries text OR at least one attachment (or both); an
    // empty composer with no attachments is a no-op.
    const hasAttachments = callbacks.hasAttachments();
    if (!text && !hasAttachments) return;
    try {
      if (state.turnRunning || state.watchPending) {
        // The busy send carries attachments like any other: the
        // server queues them with the text and the dispatched turn
        // receives them. The tray clears with the textarea — the
        // bytes rode this POST.
        await api.sendChatMessage(state.selected, text,
          hasAttachments ? callbacks.getAttachments() : null);
        maybePromoteOnSend();
        el.chatInput.value = "";
        callbacks.clearAttachments();
        // No queue refresh here: the server's busy-send path publishes
        // `queued` on the chat's own channel and the strip appends the
        // row in place when the event lands.
        return;
      }
      await api.sendChatMessage(state.selected, text,
        callbacks.getAttachments());
      maybePromoteOnSend();
      el.chatInput.value = "";
      // The tray clears together with the textarea: the bytes rode
      // this POST, so they are no longer pending.
      callbacks.clearAttachments();
      callbacks.setTurnRunning(true);
      callbacks.showThinking();
    } catch (err) {
      // The server's error message (e.g. an oversized image) is shown
      // verbatim in a toast; the composer keeps its text and
      // attachments so the user can fix and retry.
      toast(err.message, "error");
    }
  }

  // Promotion-on-send, local apply: the server promotes a non-live
  // chat (do_later or archived) that receives a message to live and
  // publishes a status-changed event on the global "chats" channel —
  // but this tab's single EventSource may be attached to the chat's
  // own channel, so the local tab must not depend on that event's
  // delivery (same discipline as the optimistic reorder). When the
  // send landed on a non-live chat, apply the promotion locally: leave
  // the non-live view, insert the chat into the live catalogue
  // (idempotent by id), keep it selected. The record is rebuilt from
  // the row this tab rendered (the status view's catalogue entry), so
  // the insert carries title and position without a refetch; the
  // server's event is idempotent against this apply.
  function maybePromoteOnSend() {
    const chatId = state.selected;
    if (!chatId || state.viewMode === "live") return;
    const record = state.chats.find((c) => c.id === chatId);
    const wasArchived = state.viewMode === "archived";
    callbacks.applyPromotion(chatId,
      record ? { ...record } : null,
      wasArchived
        ? "Chat unarchived — message sent."
        : "Chat restored to the live list — message sent.");
  }

  // Ask the server to stop the chat: cancel the running turn (if any)
  // AND set the chat-level stop flag (the flag suppresses
  // future resume turns; the server returns 200 whenever the chat is
  // in a stoppable state, not only while a turn is running).
  //
  // After a successful stop, run the stream module's reconcile once so
  // the composer settles immediately: a stop during a turn gap or
  // while parked emits no terminal event, and a missed turn_cancelled
  // would otherwise wedge the "Thinking..." placeholder (the periodic
  // poll is disarmed while no turn is believed running). Reconcile
  // reads the chat record: when the server says no turn is running,
  // it clears the placeholder and re-enables Send. The periodic
  // reconcile stays disarmed while the chat is merely flagged — the
  // flag is durable until the user speaks again — so only this
  // one-shot reconcile covers the stopped-chat case.
  async function stop() {
    if (!state.selected) return;
    if (!state.turnRunning && !state.watchPending && !state.stopFlagged) {
      return;
    }
    try {
      await api.stopChatTurn(state.selected);
      callbacks.setStopFlagged(true);
      if (reconcile) reconcile();
      toast("Chat stopped. Send a message to resume.", "info");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // The escape hatch while the chat is parked — cancel its dangling
  // parkable calls (watch subscriptions OR subagent runs; the server
  // handles both families through the same endpoint). The server
  // appends the synthetic tool result against each dangling call (the
  // history closes) and clears the stop flag; the returned record is
  // re-rendered so the waiting indicator and the composer reset
  // immediately. An info toast names the terminated family.
  async function cancelWatch() {
    if (!state.selected || !state.watchPending) return;
    const terminated = danglingTerminatedNames();
    try {
      const chat = await api.cancelWatch(state.selected);
      callbacks.renderMessages(chat.messages || []);
      callbacks.setWatchPending(chat.watchPending);
      callbacks.setStopFlagged(chat.stopFlagged);
      const hasSubagent = terminated.indexOf("subagent") !== -1;
      const hasWatch = terminated.some(
        (name) => name !== "subagent");
      const parts = [];
      if (hasWatch) parts.push("Watch cancelled.");
      if (hasSubagent) parts.push("Subagent run(s) terminated.");
      toast(parts.join(" ") || "Cancelled.", "info");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // The names of the currently dangling parkable calls, read from the
  // rendered transcript state (chat.js keeps every message in
  // state.allMessages). Used only to phrase the cancel toast;
  // an empty list falls back to the generic wording.
  function danglingTerminatedNames() {
    const names = [];
    const answered = new Set();
    const messages = (state && state.allMessages) || [];
    for (const message of messages) {
      if (message.role === "tool" && message.tool_call_id != null) {
        answered.add(String(message.tool_call_id));
      }
    }
    for (const message of messages) {
      if (message.role !== "assistant") continue;
      for (const call of message.tool_calls || []) {
        if (call.id && !answered.has(String(call.id))) {
          const name = (call.function || {}).name || "";
          if (names.indexOf(name) === -1) names.push(name);
        }
      }
    }
    return names;
  }

  return { open, create, remove, send, stop, cancelWatch, setReconcile };
}
