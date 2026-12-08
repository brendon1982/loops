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

// Event types the server publishes on the stream.
const KNOWN_EVENTS = [
  "message", "turn_started", "turn_completed", "turn_cancelled", "turn_error",
  "duplicate_warning", "duplicate_blocked",
];

function createEventStream(deps) {
  const { api } = deps;

  const state = {
    source: null,        // the EventSource (null until first subscribe)
    chatId: null,        // the chat the stream is attached to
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

  function onReconnect() {
    if (!state.chatId || state.reconnecting) return;
    state.reconnecting = true;
    api.getChat(state.chatId)
      .then((chat) => {
        dispatch("reconnect", { chatId: chat.id, messages: chat.messages });
      })
      .catch(() => { /* the chat may be gone; nothing to reconcile */ })
      .then(() => { state.reconnecting = false; });
  }

  // One listener per event type, registered on the stream itself. The
  // handler registry is consulted at dispatch time, so subscribing later
  // needs no re-wiring of the EventSource.
  function connect() {
    if (state.source || !state.chatId) return;
    const url = "/api/events?chatId=" + encodeURIComponent(state.chatId);
    state.source = new EventSource(url);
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
  }

  // Attach the stream to a chat. Switching chats re-creates the stream;
  // the reconnect refetch on the new connection reconciles the UI.
  function attach(chatId) {
    if (state.chatId === chatId && state.source) return;
    close();
    state.chatId = chatId;
    if (chatId) connect();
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

  return { state, attach, subscribe, unsubscribe, close };
}
