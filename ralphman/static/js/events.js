"use strict";

// Owns the single Server-Sent Events stream (GET /api/events) shared by
// every view. The stream is created lazily on the first subscribe() and
// closed on pagehide. Events are dispatched to subscribers by event type
// (e.g. "message", "turn_completed"); each event payload carries the
// chatId it belongs to.
//
// On (re)connect the stream refetches the affected chat via
// api.getChat() and dispatches a "reconnect" event so the UI can
// reconcile by seq. No Last-Event-ID replay is needed: the refetch is
// the source of truth.

// Event types the server publishes on the chat stream.
const KNOWN_EVENTS = [
  "message", "turn_started", "turn_completed", "turn_cancelled", "turn_error",
  "duplicate_warning", "duplicate_blocked", "chat_updated",
  "context_usage", "compaction_recorded",
];

// Event types the server publishes on the global "chats" channel:
// chat-list-level events that must reach every tab, not just
// the one attached to the reordered chat's own channel. The chat view
// attaches the single EventSource to "chats" whenever no chat is
// selected, so these are registered on channel streams too.
// ``chat_updated`` belongs here as well: the rename is published on the
// chat's own channel AND the global channel, because the list item can
// be renamed while the stream is attached elsewhere (no chat selected,
// or a board channel) — without the global copy the list only picked
// the new title up on the next refresh (e.g. re-selecting the chat).
const CHAT_CHANNEL_EVENTS = ["chat_reordered", "chat_updated"];

// Event types the server publishes on board-scoped channels: card
// lifecycle and scheduler status on "board", goal-DB event rows
// ("card_event") on "card-<id>", and the pipeline run/step/proposal
// events on "feature-<id>" (mirrored on "board" wrapped as
// {type, data} so the board view reconciles without a second channel).
// The server multiplexes the board base layer onto card-/feature-
// connections: each board event arrives wrapped as
// {channel: "board", type, data} (see sse.py), so one EventSource
// carries the overlay plus the board base layer.
const BOARD_EVENTS = [
  "card_created", "card_updated", "card_moved", "card_deleted",
  "card_stop_requested", "scheduler_status", "card_event",
  "feature_created", "feature_updated", "feature_moved",
  "feature_deleted", "feature_stop_requested",
  "pipeline_run_started", "pipeline_run_finished",
  "pipeline_step_finished", "proposal_materialized",
  "pipeline_event",
];

function createEventStream(deps) {
  const { api } = deps;

  const state = {
    source: null,        // the EventSource (null until first subscribe)
    chatId: null,        // the chat the stream is attached to
    channel: null,       // the board channel the stream is attached to
    kind: null,          // what the current source is: "chat" or "channel"
    handlers: {},        // eventType -> [fn]
    reconnecting: false, // guard against refetch storms
  };

  function dispatch(eventType, payload) {
    const handlers = state.handlers[eventType];
    if (!handlers) return;
    for (const fn of handlers.slice()) {
      try {
        fn(payload);
      } catch (err) {
        console.error("event handler failed for " + eventType, err);
      }
    }
  }

  // Refetch the attached chat and dispatch a "reconnect" event so the UI
  // can reconcile messages (deduped by seq) and turn state. The payload
  // carries the server's authoritative turnRunning flag. If the refetch
  // fails, retry a few times before giving up: a terminal event missed
  // while the connection was down must not wedge the UI forever.
  const REFETCH_RETRIES = 3;
  const REFETCH_RETRY_DELAY_MS = 1000;

  function refetchAttempt(attempt) {
    return api.getChat(state.chatId)
      .then((chat) => {
        dispatch("reconnect", {
          chatId: chat.id,
          messages: chat.messages,
          turnRunning: Boolean(chat.turnRunning),
          // The refetched record carries the latest stored context usage,
          // so the UI can reconcile the context meter after a dropped SSE
          // connection instead of keeping a stale value.
          contextUsage: chat.contextUsage || null,
          // Watch parking: the server's watch-pending flag (dangling watch
          // call in the persisted history) so the composer reconciles
          // after a dropped SSE connection.
          watchPending: Boolean(chat.watchPending),
          // Goal 19: the chat-level stop flag (durable) so the Stop
          // button reconciles after a dropped SSE connection.
          stopFlagged: Boolean(chat.stopFlagged),
        });
      })
      .catch(() => {
        if (attempt + 1 < REFETCH_RETRIES) {
          return new Promise((resolve) => {
            setTimeout(() => {
              resolve(refetchAttempt(attempt + 1));
            }, REFETCH_RETRY_DELAY_MS);
          });
        }
        // The chat may be gone; nothing to reconcile.
      });
  }

  function onReconnect() {
    if (!state.chatId || state.reconnecting) return;
    state.reconnecting = true;
    refetchAttempt(0)
      .then(() => { state.reconnecting = false; });
  }

  // One listener per event type, registered on the stream itself. The
  // handler registry is consulted at dispatch time, so subscribing later
  // needs no re-wiring of the EventSource.
  function connect() {
    if (state.source || !state.chatId) return;
    const url = "/api/events?chatId=" + encodeURIComponent(state.chatId);
    state.source = new EventSource(url);
    state.kind = "chat";
    state.source.addEventListener("open", onReconnect);
    for (const eventType of KNOWN_EVENTS) {
      state.source.addEventListener(eventType, (event) => {
        let payload = {};
        try { payload = JSON.parse(event.data); } catch (_) { /* keep {} */ }
        dispatch(eventType, payload);
      });
    }
  }

  function close() {
    if (state.source) {
      state.source.close();
      state.source = null;
    }
    // The source is gone, so neither attachment kind is live anymore.
    state.kind = null;
  }

  // Attach the stream to a chat. The guard must compare against what the
  // current source actually IS, not just the remembered chat id: a board
  // channel attach (attachChannel) replaces the EventSource while leaving
  // state.chatId pointing at the last chat, so a same-id attach would
  // otherwise return without reconnecting and the chat would stay deaf
  // to its events. Re-create the stream whenever the live source is not
  // the chat stream for this id.
  function attach(chatId) {
    if (state.kind === "chat" && state.chatId === chatId && state.source) return;
    close();
    state.channel = null;
    state.chatId = chatId;
    if (chatId) connect();
  }

  // Attach the stream to a board-scoped channel ("board", "card-<id>"
  // or "feature-<id>"). The server multiplexes the board base layer
  // onto card-/feature- connections, so the board view's overlay
  // channel already carries the board base layer: board handlers and
  // the card_event handler coexist on this one EventSource. Switching
  // channels still re-creates the EventSource (the same discipline as
  // attach()); the chat attachment is dropped, and a later attach()
  // must re-create it for the chat.
  function attachChannel(channel) {
    if (state.kind === "channel" && state.channel === channel && state.source) return;
    close();
    state.chatId = null;
    state.channel = channel;
    if (channel) connectChannel(channel);
  }

  function connectChannel(channel) {
    if (state.source) return;
    const url = "/api/events?channel=" + encodeURIComponent(channel);
    state.source = new EventSource(url);
    state.kind = "channel";
    // Board channels carry the board event set; the global "chats"
    // channel carries the chat-list events. Both dispatch
    // through the same handler registry, so the chat view's
    // chat_reordered subscriber fires whichever channel is live.
    // Board base-layer events on card-/feature- streams arrive wrapped
    // as {channel: "board", type, data} under the event type itself;
    // the board view unwraps them in its "board" handler.
    const eventTypes = channel === "chats"
      ? CHAT_CHANNEL_EVENTS
      : (channel === "board" ? BOARD_EVENTS.concat(CHAT_CHANNEL_EVENTS)
                             : BOARD_EVENTS);
    for (const eventType of eventTypes) {
      state.source.addEventListener(eventType, (event) => {
        let payload = {};
        try { payload = JSON.parse(event.data); } catch (_) { /* keep {} */ }
        dispatch(eventType, payload);
      });
    }
  }

  function subscribe(eventType, fn) {
    (state.handlers[eventType] = state.handlers[eventType] || []).push(fn);
  }

  function unsubscribe(eventType, fn) {
    const handlers = state.handlers[eventType];
    if (!handlers) return;
    const index = handlers.indexOf(fn);
    if (index !== -1) handlers.splice(index, 1);
  }

  return { state, attach, attachChannel, subscribe, unsubscribe, close };
}
