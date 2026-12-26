"use strict";

// Owns the Server-Sent Events streams (GET /api/events) shared by every
// view. The module is a multi-stream registry: each attachment is keyed
// ("chat:<id>" or "channel:<name>") and owns an independent EventSource.
// N streams can be live at once — e.g. a chat stream and a board channel
// stream — and attaching one never touches the others. Streams are
// created lazily on the first attach() for their key and closed by the
// pagehide path (close(), all keys) or by per-key close (detach()).
// Events are dispatched to subscribers by event type (e.g. "message",
// "turn_completed"); each event payload carries the chatId it belongs
// to, and view handlers filter on it.
//
// On (re)connect a chat stream refetches its own chat via api.getChat()
// and dispatches a "reconnect" event so the UI can reconcile by seq. No
// Last-Event-ID replay is needed: the refetch is the source of truth.

// Event types the server publishes on the chat stream.
const KNOWN_EVENTS = [
  "message", "turn_started", "turn_completed", "turn_cancelled", "turn_error",
  // One in-flight phase transition ({chatId, mode: "thinking" |
  // "executing"}) — relabels the turn-running placeholder.
  "turn_status",
  "duplicate_warning", "duplicate_blocked", "chat_updated",
  "context_usage", "compaction_recorded", "watch_parked",
  "watch_resumed", "subagent_parked", "subagent_resumed",
  "queued", "queue_removed", "queue_drained",
  // One projected subagent-transcript row, published at append time
  // on the chat's own channel (the subagents dialog patches in place).
  "subagent_message",
  // One terminal run-status transition ({chatId, runId, status}), a
  // push hint only — the subagents dialog refetches the run list.
  "subagent_run_status",
];

// Event types the server publishes on the global "chats" channel:
// chat-list-level events that must reach every tab, not just
// the one attached to the reordered chat's own channel. The chat view
// attaches the "chats" channel stream whenever no chat is selected,
// so these are registered on channel streams too.
// ``chat_updated`` belongs here as well: the rename is published on the
// chat's own channel AND the global channel, because the list item can
// be renamed while a view is attached elsewhere (no chat selected, or a
// board channel) — without the global copy the list only picked the
// new title up on the next refresh (e.g. re-selecting the chat).
const CHAT_CHANNEL_EVENTS = ["chat_reordered", "chat_updated",
  "chat_created", "chat_deleted", "chat_archived",
  "chat_unarchived", "chat_do_later", "chat_undolater"];

// Event types the server publishes on board-scoped channels: card
// lifecycle and scheduler status on "board", goal-DB event rows
// ("card_event") on "card-<id>", and feature lifecycle events on
// "feature-<id>" (mirrored on "board" wrapped as {type, data} so the
// board view reconciles without a second channel). The server
// multiplexes the board base layer onto card-/feature- connections:
// each board event arrives wrapped as {channel: "board", type, data}
// (see sse.py), so one EventSource carries the overlay plus the board
// base layer.
// Event types the server publishes on the "health" channel: the
// lightweight health_updated signal from the health-bus bridge
// (health/bridge.py). The payload carries only status; the health view
// refetches the full snapshot on receipt.
const HEALTH_CHANNEL_EVENTS = ["health_updated"];

// Event types the server publishes on the "events" channel: the
// lightweight queue_event / dead_letter_event notifies the durable
// event log's write points fan out (events_log/views.py). The payloads
// name only the changed list + the durable seq; the events view
// refetches the affected list from its paged endpoint on receipt.
const EVENTS_CHANNEL_EVENTS = ["queue_event", "dead_letter_event"];

// Event types the server publishes on the "runs" channel: the
// runs_updated signal the log exporter fans out after a flush appends
// new rows to the .ralph tree (log_exporter.py). The payload names the
// run and the high-water seq; the logs view refetches the list on
// receipt.
const RUNS_CHANNEL_EVENTS = ["runs_updated"];

const BOARD_EVENTS = [
  "card_created", "card_updated", "card_moved", "card_deleted",
  "card_stop_requested", "scheduler_status", "card_event",
  "feature_created", "feature_updated", "feature_moved",
  "feature_deleted", "feature_stop_requested",
  // Feature lifecycle: feature_archived / feature_unarchived must be
  // registered as DOM listeners on the channel stream — an
  // unregistered event name is never received on that EventSource, so
  // the board's archive reconcile (board-stream.js refresh) never ran.
  "feature_archived", "feature_unarchived",
];

function createEventStream(deps) {
  const { api } = deps;

  // Flat dispatch registry: eventType -> [fn]. Every stream dispatches
  // through it, so a subscriber receives that event type whichever
  // stream publishes it (view handlers filter by chatId / channel).
  const handlers = {};

  // The live-stream registry: key ("chat:<id>" or "channel:<name>") ->
  // {source, kind, chatId?, channel?, reconnecting}.
  const state = { streams: new Map() };

  function dispatch(eventType, payload) {
    const fns = handlers[eventType];
    if (!fns) return;
    for (const fn of fns.slice()) {
      try {
        fn(payload);
      } catch (err) {
        console.error("event handler failed for " + eventType, err);
      }
    }
  }

  // Refetch the entry's chat and dispatch a "reconnect" event so the UI
  // can reconcile messages (deduped by seq) and turn state. The payload
  // carries the server's authoritative turnRunning flag. If the refetch
  // fails, retry a few times before giving up: a terminal event missed
  // while the connection was down must not wedge the UI forever.
  const REFETCH_RETRIES = 3;
  const REFETCH_RETRY_DELAY_MS = 1000;

  function refetchAttempt(entry, attempt) {
    return api.getChat(entry.chatId)
      .then((chat) => {
        dispatch("reconnect", {
          chatId: chat.id,
          messages: chat.messages,
          turnRunning: Boolean(chat.turnRunning),
          // The in-flight mode ("thinking" / "executing"): the
          // placeholder re-seeds from the record so a phase event
          // missed while the connection was down cannot leave a
          // stale label. Falls back to the default when the value
          // is absent or unknown (STATUS_MODE_DEFAULT lives in
          // status-modes.js, loaded before this file).
          turnMode: STATUS_MODES.has(chat.turnMode)
            ? chat.turnMode : STATUS_MODE_DEFAULT,
          // The refetched record carries the latest stored context usage,
          // so the UI can reconcile the context meter after a dropped SSE
          // connection instead of keeping a stale value.
          contextUsage: chat.contextUsage || null,
          // Watch parking: the server's watch-pending flag (dangling watch
          // call in the persisted history) so the composer reconciles
          // after a dropped SSE connection.
          watchPending: Boolean(chat.watchPending),
          // The chat-level stop flag (durable) so the Stop
          // button reconciles after a dropped SSE connection.
          stopFlagged: Boolean(chat.stopFlagged),
        });
      })
      .catch(() => {
        if (attempt + 1 < REFETCH_RETRIES) {
          return new Promise((resolve) => {
            setTimeout(() => {
              resolve(refetchAttempt(entry, attempt + 1));
            }, REFETCH_RETRY_DELAY_MS);
          });
        }
        // The chat may be gone; nothing to reconcile.
      });
  }

  function onReconnect(entry) {
    if (!entry.chatId || entry.reconnecting) return;
    entry.reconnecting = true;
    refetchAttempt(entry, 0)
      .then(() => { entry.reconnecting = false; });
  }

  // Per-channel reconnect hook placeholder: channel streams have no
  // per-key refetch discipline yet, so their open handler is a no-op.
  function onChannelReconnect() {}

  // One listener per event type, registered on the entry's own
  // EventSource. The handler registry is consulted at dispatch time, so
  // subscribing later needs no re-wiring of any EventSource.
  function connectChat(chatId) {
    const key = "chat:" + chatId;
    if (state.streams.has(key)) return;
    const entry = { source: null, kind: "chat", chatId: chatId,
                    reconnecting: false };
    const url = "/api/events?chatId=" + encodeURIComponent(chatId);
    entry.source = new EventSource(url);
    entry.source.addEventListener("open", () => onReconnect(entry));
    for (const eventType of KNOWN_EVENTS) {
      entry.source.addEventListener(eventType, (event) => {
        let payload = {};
        try { payload = JSON.parse(event.data); } catch (_) { /* keep {} */ }
        dispatch(eventType, payload);
      });
    }
    state.streams.set(key, entry);
  }

  function connectChannel(channel) {
    const key = "channel:" + channel;
    if (state.streams.has(key)) return;
    const entry = { source: null, kind: "channel", channel: channel };
    const url = "/api/events?channel=" + encodeURIComponent(channel);
    entry.source = new EventSource(url);
    entry.source.addEventListener("open", onChannelReconnect);
    // Board channels carry the board event set; the global "chats"
    // channel carries the chat-list events. Both dispatch
    // through the same handler registry, so the chat view's
    // chat_reordered subscriber fires whichever channel publishes it.
    // Board base-layer events on card-/feature- streams arrive wrapped
    // as {channel: "board", type, data} under the event type itself;
    // the board view unwraps them in its "board" handler.
    const eventTypes = channel === "chats"
      ? CHAT_CHANNEL_EVENTS
      : channel === "health"
        ? HEALTH_CHANNEL_EVENTS
        : channel === "events"
          ? EVENTS_CHANNEL_EVENTS
          : channel === "runs"
            ? RUNS_CHANNEL_EVENTS
            : (channel === "board"
               ? BOARD_EVENTS.concat(CHAT_CHANNEL_EVENTS)
               : BOARD_EVENTS);
    for (const eventType of eventTypes) {
      entry.source.addEventListener(eventType, (event) => {
        let payload = {};
        try { payload = JSON.parse(event.data); } catch (_) { /* keep {} */ }
        dispatch(eventType, payload);
        // A plain board channel also delivers each event under "board"
        // in the {channel, type, data} shape the multiplexed
        // card-/feature- wrapper produces, so board-view handlers see
        // one shape on every channel. On card-/feature- streams the
        // server already sends the "board" event name for base-layer
        // events, so no synthetic dispatch there.
        if (channel === "board") {
          dispatch("board", {
            channel: "board",
            type: payload && payload.type ? payload.type : eventType,
            data: payload && payload.data,
          });
        }
      });
    }
    state.streams.set(key, entry);
  }

  // Close the stream for one attachment key. The capability exists for
  // views that want to drop a stream; the pagehide path uses close()
  // over all keys instead.
  function closeKey(key) {
    const entry = state.streams.get(key);
    if (!entry) return;
    entry.source.close();
    state.streams.delete(key);
  }

  // Attach (or no-op) the stream for a chat. Attaching a chat never
  // closes other streams — the registry keys them independently. Each
  // live chat key keeps its own stream: a later attach(<other id>)
  // opens a second chat stream and leaves the first one alone (a view
  // that wants to drop one calls closeKey("chat:<id>")).
  // attach(null) is a no-op (nothing to attach).
  function attach(chatId) {
    if (!chatId) return;
    connectChat(chatId);
  }

  // Attach (or no-op) the stream for a board-scoped channel ("board",
  // "card-<id>" or "feature-<id>"). The server multiplexes the board
  // base layer onto card-/feature- connections, so the board view's
  // overlay channel already carries the board base layer: board
  // handlers and the card_event handler coexist on this one
  // EventSource. Like attach(), attaching another channel leaves
  // existing streams (including chat streams) alone.
  function attachChannel(channel) {
    if (state.streams.has("channel:" + channel)) return;
    connectChannel(channel);
  }

  // Close ALL live streams (the pagehide path).
  function close() {
    for (const key of Array.from(state.streams.keys())) closeKey(key);
  }

  function subscribe(eventType, fn) {
    (handlers[eventType] = handlers[eventType] || []).push(fn);
  }

  function unsubscribe(eventType, fn) {
    const fns = handlers[eventType];
    if (!fns) return;
    const index = fns.indexOf(fn);
    if (index !== -1) fns.splice(index, 1);
  }

  return { state, attach, attachChannel, subscribe, unsubscribe,
           close, closeKey };
}
