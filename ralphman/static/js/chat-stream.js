"use strict";

// Chat event-stream wiring + turn-state safety net (goal CS3): the
// stream subscriptions and the reconcile loop, extracted from chat.js.
// Factory style (like the other view modules): createChatStreamModule(deps)
// returns the module's functions; chat.js constructs it once and calls
// wireStream() from its own wire().
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   el        — the chat module's element map (chatContextMeter is the
//               header meter the context_usage / reconnect handlers
//               update in place).
//   state     — the chat module's state object, passed by reference.
//               state.selected drives the per-event chatId guards,
//               state.turnRunning is the turn UI flag, state.chats is
//               the catalogue the chat_updated / chat_reordered
//               handlers patch in place. The fields are NOT duplicated
//               here.
//   api       — for reconcile's authoritative refetch (api.getChat).
//   stream    — the shared event stream (events.js); wireStream is a
//               no-op when it is absent.
//   callbacks — the chat.js functions the stream handlers drive:
//               appendMessage, setTurnRunning, showThinking /
//               hideThinking / setTurnThinkingMode (the thinking
//               placeholder API from
//               chat-thinking.js), renderContextMeter (the parameterised global from
//               chat-helpers.js), renderMessages, renderList, refresh,
//               markCompactedSet (chat-messages.js: in-place
//               compacted markers), appendQueueRow / removeQueueRow /
//               clearQueue (chat-queue.js: in-place queue-strip row
//               operations for the `queued` / `queue_removed` /
//               `queue_drained` events).
//   updateListItemTitle — the chat-list module's in-place title patch
//               (chat_updated rename handling); chat.js passes
//               list.updateListItemTitle through.
//   subagents — the chat-subagents module (the `subagent_message`
//               live path, the `subagent_run_status` terminal-status
//               refresh, and the reconnect run-list refresh).
//
// sortChats lives in chat-helpers.js; renderContextMeter lives in
// chat-helpers.js (all loaded before this file).

function createChatStreamModule(deps) {
  const { el, state, api, stream, callbacks, subagents } = deps;
  const { appendMessage, setTurnRunning, showThinking, hideThinking,
          setTurnThinkingMode, renderContextMeter, renderMessages,
          renderList, refresh, updateListItemTitle, markCompactedSet,
          setStopFlagged,
          refreshQueue,
          dropSelectedChat, applyChatRecord, appendQueueRow,
          removeQueueRow, clearQueue, applyStatusEvent } = callbacks;

  // -- event-stream wiring ------------------------------------------------
  // The stream is attached to the selected chat; every `message` event is
  // appended (deduped by seq) and the turn lifecycle events drive the
  // thinking indicator and the Stop button.

  function wireStream() {
    if (!stream) return;
    stream.subscribe("message", (message) => {
      if (!state.selected || message.chatId !== state.selected) return;
      appendMessage(message);
      // No queue refresh here on purpose: the queue strip is push-
      // driven. The server publishes `queued` / `queue_removed` /
      // `queue_drained` on this chat's own channel at the moments the
      // queue changes, and the handlers below patch the strip in
      // place. A dispatched row leaves the strip when the dispatcher
      // drains the batch (queue_drained), not when its message event
      // lands — a message event says nothing about the queue.
    });
    // Queue strip, push-driven: the server publishes granular queue
    // events on the chat's own channel and the strip is patched IN
    // PLACE — no per-event refetch (same discipline as the
    // chat_updated title patching). `queued` appends one row, so a
    // busy send shows up without the POST path re-reading the server;
    // `queue_removed` drops the deleted row; `queue_drained` clears
    // the strip after a batch dispatch. The recovery paths (reconnect
    // and reconcile) keep their refresh() as the backstop for events
    // missed while the connection was down.
    stream.subscribe("queued", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      if (appendQueueRow) {
        appendQueueRow({ id: payload.id, text: payload.text,
                         created: payload.created,
                         attachments: payload.attachments });
      }
    });
    stream.subscribe("queue_removed", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      if (removeQueueRow) removeQueueRow(payload.id);
    });
    stream.subscribe("queue_drained", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      if (clearQueue) clearQueue();
    });
    stream.subscribe("turn_started", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      setTurnRunning(true);
      // Show the placeholder for remotely-started turns too: a turn
      // the dispatcher spawned (a queued message drained after a
      // completion, a watch-resumed turn) emits no local send path,
      // so this event is the only delivery — without it the turn ran
      // to completion with no indicator if no re-render happened in
      // between. Terminal events (turn_completed / turn_cancelled /
      // turn_error below) hide the placeholder.
      showThinking();
      // The mode is real client state and is NOT reset here (see the
      // `turn_status` handler): turn_started shows the placeholder as
      // it always did — thinking is the module default until the
      // engine's first phase event lands.
      // Mirror-sync: the server clears the durable stop flag at
      // spawn/dispatch time (before the turn exists), so by the time
      // turn_started is published the server-side flag is already
      // false — this event is the only delivery of that fact to an
      // open view. Clearing the mirror here keeps the UI's flag from
      // going stale until the next reconnect refetch.
      if (callbacks.setStopFlagged) {
        callbacks.setStopFlagged(false);
      }
    });
    // The turn's in-flight phase: the engine publishes `turn_status`
    // ({chatId, mode: "thinking" | "executing"}) — "thinking" just
    // before every model call (the API client is non-streaming, so
    // "in flight" is the semantics) and "executing" per tool call.
    // It relabels the placeholder only; visibility stays owned by
    // turn_started / the terminal events. A MISSED `turn_status`
    // event is fire-and-forget SSE (no replay), so the accepted gap
    // is only a missed TRANSITION between the record refetches:
    // every chat open and every reconnect refetch re-seeds the mode
    // from the record's `turnMode` (the server mirrors each phase
    // onto it), so the placeholder never carries a stale label for
    // long.
    stream.subscribe("turn_status", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      setTurnThinkingMode(payload.mode);
    });
    // Parked-turn notifications, push-driven, in both directions: the
    // engine publishes `watch_parked` (a watch subscription parked the
    // turn), `subagent_parked` (a subagent batch parked it), and their
    // `*_resumed` counterparts when the delivery answers the batch on
    // the chat's own channel (banner and composer state change without
    // a refetch). Both families drive the SAME waiting banner through
    // setWatchPending — the UI state is family-neutral; the watch
    // payload's structured fields (name/target/until) stay available
    // for a richer banner later. A MISSED event in either direction
    // (the bus drops slow subscribers) is a deliberately accepted gap:
    // the banner then reconciles on the next open / reconnect refetch,
    // and a send attempt while parked still gets the server's 409.
    const setParked = (pending) => (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      if (callbacks.setWatchPending) callbacks.setWatchPending(pending);
    };
    stream.subscribe("watch_parked", setParked(true));
    stream.subscribe("subagent_parked", setParked(true));
    stream.subscribe("watch_resumed", setParked(false));
    stream.subscribe("subagent_resumed", setParked(false));
    // Subagent transcripts: the engine publishes every appended run
    // row as `subagent_message` ({chatId, runId, event}) on the
    // chat's own channel. The subagents dialog (chat-subagents.js)
    // patches the open tab in place and keeps other runs' cached
    // transcripts in sync (patch-in-place, no per-event refetch);
    // events that land while the dialog is closed only refresh the
    // run list, so the header button's visibility follows the runs'
    // status. The events for OTHER chats are dropped before any
    // handler runs.
    stream.subscribe("subagent_message", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      const handled = subagents && subagents.appendLiveEvent(payload);
      if (!handled && subagents) subagents.refreshRuns();
    });
    // Terminal run-status transitions: the server publishes
    // `subagent_run_status` ({chatId, runId, status}) when a run
    // reaches a terminal status. The run RECORD is the source of
    // truth (the event is a push hint), so the handler refetches the
    // run list — while the dialog is open that re-renders the rail,
    // the header, and the Result view (the delivered report replaces
    // the placeholder); while it is closed the refetch keeps the
    // header button's run list in sync. The module's refreshRuns
    // owns the chat/generation guards and the failed-fetch fallback.
    stream.subscribe("subagent_run_status", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      if (subagents) subagents.refreshRuns();
    });
    // Duplicate-ladder events: toast notices so the user can see why
    // the turn stalled on repeated tool calls (rare statuses belong in
    // toasts, not the transcript or a status line).
    stream.subscribe("duplicate_warning", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      toast("Repeated tool call detected: " + (payload.command || "unknown"), "warning");
    });
    stream.subscribe("duplicate_blocked", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      toast("Duplicate tool call blocked: " + (payload.command || "unknown"), "error");
    });
    for (const type of ["turn_completed", "turn_cancelled"]) {
      stream.subscribe(type, (payload) => {
        if (!state.selected || payload.chatId !== state.selected) return;
        setTurnRunning(false);
        hideThinking();
        if (type === "turn_cancelled") {
          toast("Turn stopped.", "info");
        }
        // No queue refresh here: the terminal state ends the turn and
        // the dispatcher drains the batch, publishing `queue_drained`
        // on this chat's own channel — the strip clears itself in
        // place when that event lands (a failed/deferred drain leaves
        // the rows queued, and the row is genuinely still queued).
        refresh();
      });
    }
    // Turn failures are deliberately NOT selection-guarded: an error
    // that must be seen persists, so a turn dying in a chat the user is
    // NOT watching (on the board, or another chat) still surfaces — the
    // toast names the chat via the local catalogue's title (generic
    // prefix when the chat is unknown to this tab). The severity is
    // "error": the card persists until dismissed. The placeholder / Stop
    // button for the selected chat are only cleared when the failing
    // turn is the one being watched (guarded, like every other turn
    // event).
    stream.subscribe("turn_error", (payload) => {
      toast(chatTitlePrefix(payload.chatId)
        + (payload.error || "The turn failed."), "error");
      if (state.selected && payload.chatId === state.selected) {
        setTurnRunning(false);
        hideThinking();
        refresh();
      }
    });
    // Context meter: the engine publishes the token usage of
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
      updateListItemTitle(chatId, title);
      if (state.selected === chatId) {
        el.chatTitle.textContent = title;
      }
    });
    // Reorder propagation: another tab/window moved this chat.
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
    // Delete propagation: another tab deleted a chat. The row leaves
    // the catalogue in place (no refetch); when the deleted chat is
    // the open one, chat.js's dropSelectedChat closes its stream and
    // resets the panels (the reconciliation that used to hide inside
    // refresh()'s fetch now lives here).
    stream.subscribe("chat_deleted", (payload) => {
      const chatId = payload.chatId;
      if (!chatId) return;
      if (state.selected === chatId) {
        if (dropSelectedChat) dropSelectedChat(chatId);
        return;
      }
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index === -1) return;
      state.chats.splice(index, 1);
      renderList();
    });
    // Status-out-of-live propagation: another tab moved this chat
    // out of live (archived or do-latered; the payload carries only
    // the chat id, published on the global "chats" channel). The
    // shell's drop path owns it in EVERY view mode: it removes the
    // row wherever the sidebar is showing it (the live catalogue, or
    // the non-live listing while a status view is on — state.chats
    // holds those rows — with the stashed live catalogue dropped in
    // step so the row does not reappear on the way back), and when
    // the chat is the open one it closes the stream and resets the
    // panels. An unknown id is a no-op.
    stream.subscribe("chat_archived", (payload) => {
      const chatId = payload.chatId;
      if (!chatId) return;
      if (dropSelectedChat) dropSelectedChat(chatId);
    });
    stream.subscribe("chat_do_later", (payload) => {
      const chatId = payload.chatId;
      if (!chatId) return;
      if (dropSelectedChat) dropSelectedChat(chatId);
    });
    // Promotion propagation: another tab restored this chat to live
    // (undolatered or unarchived — or it was promoted by a send
    // there). The payload carries the chat row's id/title/position
    // (the chat_created trio), so this tab inserts it into the live
    // catalogue in place via the shell's promotion apply (exit the
    // status view the chat LEFT when it is open, drop that view's
    // row, toast). Idempotent by chat id: the local tab's own applies
    // (send on a non-live chat, the row flyout) land first and the
    // event applies silently on top of them.
    function applyStatusPromotion(chatId, leftStatus, payload) {
      const record = payload.title
        ? { id: chatId, title: payload.title, position: payload.position }
        : null;
      if (applyStatusEvent) applyStatusEvent(chatId, leftStatus, record);
    }
    stream.subscribe("chat_undolater", (payload) => {
      const chatId = payload.chatId;
      if (!chatId) return;
      applyStatusPromotion(chatId, "do_later", payload);
    });
    stream.subscribe("chat_unarchived", (payload) => {
      const chatId = payload.chatId;
      if (!chatId) return;
      applyStatusPromotion(chatId, "archived", payload);
    });
    // Create propagation: another tab created a chat and published its
    // record. Insert it in place (same discipline as
    // chat_reordered: sortChats + renderList). The apply is idempotent
    // by chatId — the creating tab applied the record optimistically,
    // and the server's event may still arrive on its own global-channel
    // stream.
    stream.subscribe("chat_created", (payload) => {
      const chatId = payload.chatId;
      if (!chatId || !payload.title) return;
      if (state.chats.some((c) => c.id === chatId)) return;
      if (applyChatRecord) {
        applyChatRecord({ id: chatId, title: payload.title,
                          position: payload.position });
      }
    });
    // Compaction propagation: the compact tool recorded a
    // compaction and the server published the recorded tool_call_ids
    // plus the mode-aware dropped set (additive keys; old payloads
    // carry only the ids). Flag the matching bubbles in place (marker
    // class + label, idempotent) and the retained transcript, so the
    // marker shows the moment the event arrives — no full re-render,
    // no clear-and-rebuild churn. The dropped set marks the SAME rows
    // the next refetch flags.
    stream.subscribe("compaction_recorded", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      markCompactedSet(payload);
    });
    // Reconnect reconciliation: the stream refetched the chat after an
    // SSE (re)connect. Re-render the messages (deduped by seq, scroll-
    // neutral: { follow: false } keeps a user who scrolled up to read
    // history exactly where they were; a bottom-pinned view stays
    // pinned) and reconcile the turn UI against the server's
    // authoritative state, so a terminal event missed while the
    // connection was down cannot wedge the "Thinking..." indicator
    // forever.
    stream.subscribe("reconnect", (payload) => {
      if (!state.selected || payload.chatId !== state.selected) return;
      renderMessages(payload.messages || [], { follow: false });
      // Subagent state is recovery-backed too: a run event missed
      // while the connection was down has no other delivery, so the
      // run list (and with it the header button's visibility) refetches.
      if (subagents) subagents.refreshRuns();
      const running = Boolean(payload.turnRunning);
      setTurnRunning(running);
      // Watch parking: the reconnect payload carries the refetched chat
      // record, so the watch-pending flag is reconciled here too (the
      // server may have parked the chat on a watch while the connection
      // was down).
      if (callbacks.setWatchPending) {
        callbacks.setWatchPending(Boolean(payload.watchPending));
      }
      // The durable chat-level stop flag reconciles here too — it is
      // mirrored server state, consumed only as chat state (the Stop
      // button's visibility is derived from turnRunning/watchPending).
      if (callbacks.setStopFlagged) {
        callbacks.setStopFlagged(Boolean(payload.stopFlagged));
      }
      // Queue strip: the reconnect payload carries no queue, so the
      // strip re-fetches. KEEP: this is a recovery path — queue
      // events missed while the connection was down (a batch drain
      // empties the whole queue at once) have no other delivery, and
      // the refresh is the backstop for the push-driven events.
      if (refreshQueue) refreshQueue();
      // A turn still running server-side restores the placeholder (a
      // turn_started event never re-fires for a turn that started
      // before the connection dropped); a finished turn hides it.
      // The mode is re-seeded from the record too (`turnMode` rides
      // the refetch): a phase event missed while the connection was
      // down must not leave the placeholder on a stale label.
      setTurnThinkingMode(payload.turnMode || STATUS_MODE_DEFAULT);
      if (running) {
        showThinking();
      } else {
        hideThinking();
      }
      // Reconcile the context meter from the refetched record:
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

  // The "<title>: " prefix for an unguarded turn_error toast: names
  // the chat the failure belongs to. Resolved from the local catalogue
  // (state.chats); an unknown chat falls back to a generic prefix so
  // the user still knows a chat's turn died.
  function chatTitlePrefix(chatId) {
    const chat = state.chats.find((c) => c.id === chatId);
    return (chat && chat.title ? chat.title : "A chat") + ": ";
  }

  // How often the turnRunning safety net polls the server while a turn
  // may be running (see wireStream).
  const RECONCILE_INTERVAL_MS = 12000;

  // Safety net: ask the server for the selected chat's authoritative
  // state and reconcile the turn UI. If the server says no turn is
  // running but the UI thinks one is (a terminal event was missed, e.g.
  // dropped by the server's event bus), clear the thinking indicator and
  // re-enable Send. The refetch doubles as a message reconciliation, so
  // it reuses the "reconnect" path (renderMessages dedupes by seq) —
  // scroll-neutral ({ follow: false }), so a user who scrolled up to
  // read history mid-turn is never yanked to the bottom by the poll.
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
    // The refetch doubles as message reconciliation either way
    // (renderMessages dedupes by seq); scroll-neutral so a scrolled-up
    // view keeps its position.
    renderMessages(chat.messages || [], { follow: false });
    if (chat.turnRunning) {
      // Still running: re-seed the mode from the record so a
      // `turn_status` transition missed while the server's bus was
      // busy cannot leave a stale label (the record mirrors every
      // phase the manager applied).
      setTurnThinkingMode(chat.turnMode || STATUS_MODE_DEFAULT);
      return;
    }
    // The missed terminal state may have dispatched the queued batch
    // (its `queue_drained` event was missed too — that is why the
    // reconcile ran). KEEP: recovery path, the refetch is the
    // backstop for the push-driven queue events.
    if (refreshQueue) refreshQueue();
    setTurnRunning(false);
    hideThinking();
  }

  return { wireStream, reconcile };
}