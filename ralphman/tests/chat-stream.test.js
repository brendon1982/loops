"use strict";


// Tests for the chat module's stream plumbing: cross-tab
// delivery on the global chats channel, catalogue events
// (chat_created / chat_deleted), and connection pile-up on chat
// switch (static/js/chat.js stream wiring).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat stream: cross-tab, catalogue events, pile-up", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: setup() (chat-test-helpers.js) refills these
  // getters' backing state on every call; reading them inside each
  // test (not at import time) is what keeps them in sync with boot.
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, ctx = acc.ctx, chat = acc.chat;
  let confirmDialog = acc.confirmDialog, fetchMock = acc.fetchMock,
    streamStub = acc.streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM (matches
    // the original single-file semantics).
    dom = acc.dom; ctx = acc.ctx; chat = acc.chat;
    confirmDialog = acc.confirmDialog; fetchMock = acc.fetchMock;
    streamStub = acc.streamStub;
    return p;
  };

it("attaches the global chats channel when no chat is selected", async () => {
  await setup();
  await chat.refresh();
  // No chat selected: the single EventSource must be attached to the
  // global "chats" channel so chat_reordered events from other tabs
  // reach the list. attach(null) would leave it closed.
  expect(streamStub.attachedChannels).toContain("chats");
  expect(streamStub.attached).not.toContain(null);
});

it("chat_reordered on the global channel re-sorts the list", async () => {
  await setup();
  await chat.refresh();
  // The stream is attached to the global "chats" channel (no chat
  // selected) and another tab reordered c2: the event arrives on the
  // live channel and the list re-sorts without a refresh.
  expect(streamStub.attachedChannels).toContain("chats");
  streamStub.emit("chat_reordered", { chatId: "c2", position: 0.5 });
  const items = chatItems();
  expect(items).toHaveLength(2);
  expect(items[0].dataset.chatId).toBe("c2");
  expect(items[1].dataset.chatId).toBe("c1");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
});

// -- catalogue events: chat_created / chat_deleted ------------------------
// Creation and deletion are push-driven on the global "chats"
// channel: the handlers patch state.chats in place (no refetch), and
// the initial GET /api/chats happens once per page load (ensureLoaded).

it("ensureLoaded fetches the catalogue once per page load", async () => {
  await setup();
  await chat.ensureLoaded();
  await chat.ensureLoaded();
  const listGets = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats");
  expect(listGets).toHaveLength(1);
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
});

it("chat_created inserts the chat in place without a refetch", async () => {
  await setup();
  // Another tab created a chat and published its record on the
  // global "chats" channel: the row inserts in position order.
  streamStub.emit("chat_created", {
    chatId: "c0", title: "Zeroth", position: 0.5,
  });
  const items = chatItems();
  expect(items).toHaveLength(3);
  expect(items[0].dataset.chatId).toBe("c0");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c0", "c1", "c2"]);
  const listGets = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats");
  expect(listGets).toHaveLength(1);
});

it("chat_created is ignored for a chat already in the catalogue", async () => {
  await setup();
  await chat.refresh();
  // The creating tab applied the record optimistically; the server's
  // event may still arrive — applying it again must not duplicate.
  streamStub.emit("chat_created",
    { chatId: "c1", title: "Renamed", position: 1 });
  expect(chatItems()).toHaveLength(2);
  expect(chat.state.chats.find((c) => c.id === "c1").title)
    .toBe("First");
});

it("chat_deleted removes the row in place without a refetch", async () => {
  await setup();
  // Another tab deleted c1: its row leaves the list, no refetch.
  streamStub.emit("chat_deleted", { chatId: "c1" });
  const items = chatItems();
  expect(items).toHaveLength(1);
  expect(items[0].dataset.chatId).toBe("c2");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
  const listGets = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats");
  expect(listGets).toHaveLength(1);
});

it("chat_deleted on the selected chat drops the selection and closes its stream", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(chat.state.selected).toBe("c1");
  // The open chat was deleted elsewhere: the selection drops, the
  // panels reset, and the chat's EventSource is closed (no lingering
  // stream).
  streamStub.emit("chat_deleted", { chatId: "c1" });
  expect(chat.state.selected).toBe(null);
  expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
  expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
  expect(messageDivs()).toHaveLength(0);
  expect(streamStub.closedKeys).toContain("chat:c1");
  // The "chats" channel stream is never touched by a chat deletion.
  expect(streamStub.closedKeys).not.toContain("channel:chats");
});

it("chat_deleted ignores an unknown chatId", async () => {
  await setup();
  await chat.refresh();
  streamStub.emit("chat_deleted", { chatId: "nope" });
  expect(chatItems()).toHaveLength(2);
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
});

it("chat_created / chat_deleted handlers guard a missing chatId", async () => {
  await setup();
  await chat.refresh();
  streamStub.emit("chat_created", { title: "No id" });
  streamStub.emit("chat_deleted", {});
  expect(chatItems()).toHaveLength(2);
});

it("selecting a chat keeps the chats channel live alongside the chat stream", async () => {
  // Multi-stream registry: attaching the chat stream is keyed by
  // chat:<id> and never touches the "chats" channel stream (and vice
  // versa). Both stay live so chat-list events (rename/reorder from
  // other tabs) keep reaching the list while a chat is open.
  await setup();
  await chat.refresh();
  expect(streamStub.attachedChannels).toContain("chats");
  await chat.open("c1");
  // With a chat selected the chat stream is live, so the per-chat
  // events (messages, turn state) keep flowing — and the chats
  // channel stream survives next to it.
  expect(streamStub.attached).toContain("c1");
  expect(streamStub.attachedChannels).toContain("chats");
  expect(streamStub.closedChannels).not.toContain("chats");
});

it("attaching the chat stream never closes another view's board channel", async () => {
  // Simultaneous live listeners: the board view holds its permanent
  // channel=board stream while the chat view is visible. The chat
  // view's attach() must not disturb it (no detach/reattach on view
  // switch — the registry keys every attachment independently).
  await setup();
  await chat.refresh();
  // Stand in for the board view's permanent attachment.
  streamStub.attachChannel("board");
  await chat.open("c1");
  expect(streamStub.attached).toContain("c1");
  expect(streamStub.attachedChannels).toContain("board");
  expect(streamStub.closedChannels).not.toContain("board");
  // A later refresh (view switch back to chat) re-attaches the chat
  // key as a no-op; the board stream is still untouched.
  await chat.refresh();
  expect(streamStub.attachedChannels).toContain("board");
  expect(streamStub.closedChannels).not.toContain("board");
});

// -- connection pile-up: closing the previous chat's stream on switch ----
//
// The registry keys every attachment independently and an attach() never
// closes another key, so the chat view owns the bound: switching to a
// different chat closes the previous chat:<id> stream. Without it every
// visited chat keeps an EventSource alive until the browser's
// per-origin connection cap (~6 on HTTP/1.x) stalls new requests —
// including REST calls.

it("closing a chat switch closes only the previous chat key", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c2",
      body: { id: "c2", title: "Second", created: 300, updated: 400,
              messages: [] } },
  ]);
  await chat.refresh();
  await chat.open("c1");
  expect(streamStub.attached).toEqual(["c1"]);
  // Switch to another chat: the previous chat's stream is closed and
  // exactly one chat stream is live afterwards.
  await chat.open("c2");
  expect(streamStub.closedKeys).toEqual(["chat:c1"]);
  expect(streamStub.attached).toEqual(["c2"]);
  // The global "chats" channel stream is never closed by a chat
  // switch: it is a single-key stream that must stay live.
  expect(streamStub.attachedChannels).toContain("chats");
  expect(streamStub.closedChannels).not.toContain("chats");
});

it("re-selecting the same chat does not close its stream", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  await chat.open("c1");
  await chat.open("c1");
  expect(streamStub.closedKeys).toEqual([]);
  expect(streamStub.attached).toEqual(["c1"]);
});

it("deselecting the open chat closes its stream", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    { method: "GET", url: "/api/chats",
      body: { chats: [{ ...CHATS[1] }] } },
  ]);
  await chat.refresh();
  await chat.open("c1");
  expect(streamStub.attached).toEqual(["c1"]);
  dom.getElementById("btn-delete-chat").click();
  await flush();
  confirmDialog.shadowRoot.querySelector(".modal-ok").click();
  await flush();
  await flush();
  // The selection is gone (deleted chat): its stream must not linger,
  // and the global "chats" channel takes over the list events.
  expect(chat.state.selected).toBe(null);
  expect(streamStub.closedKeys).toEqual(["chat:c1"]);
  expect(streamStub.attached).toEqual([]);
  expect(streamStub.attachedChannels).toContain("chats");
  expect(streamStub.closedChannels).not.toContain("chats");
});

it("refresh() drops the stale chat stream when the selection vanishes", async () => {
  // The selected chat is deleted in another tab: the next refresh
  // drops the selection and must close the stale chat stream, so the
  // deleted chat's EventSource does not linger.
  let listCalls = 0;
  await setup([
    { method: "GET", url: "/api/chats", body: () => {
      listCalls++;
      return { chats: listCalls === 1 ? chatsFixture() : [{ ...CHATS[1] }] };
    } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  await chat.open("c1");
  expect(streamStub.attached).toEqual(["c1"]);
  await chat.refresh();
  expect(chat.state.selected).toBe(null);
  expect(streamStub.closedKeys).toEqual(["chat:c1"]);
  expect(streamStub.attached).toEqual([]);
});

it("a chat switch never closes the board or chats channel streams", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c2",
      body: { id: "c2", title: "Second", created: 300, updated: 400,
              messages: [] } },
  ]);
  await chat.refresh();
  // Stand in for the board view's permanent attachment.
  streamStub.attachChannel("board");
  await chat.open("c1");
  await chat.open("c2");
  // Only the chat: key was closed; the single-key channel streams
  // (board, chats) stay live across the switch.
  expect(streamStub.closedKeys).toEqual(["chat:c1"]);
  expect(streamStub.closedChannels).toEqual([]);
  expect(streamStub.attachedChannels).toContain("board");
  expect(streamStub.attachedChannels).toContain("chats");
});

it("a chat switch through the real registry leaves one live chat stream", async () => {
  // End-to-end through events.js's registry (fake EventSource): clicking
  // through two chats opens one chat stream at a time and closes the
  // previous one's EventSource, so the connection count stays bounded
  // (the browser's ~6-per-origin cap is what the pile-up exhausted).
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c2",
      body: { id: "c2", title: "Second", created: 300, updated: 400,
              messages: [] } },
  ]);
  const sources = [];
  ctx.EventSource = class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.closed = false;
      sources.push(this);
    }
    addEventListener() {}
    close() { this.closed = true; }
  };
  const stream = ctx.createEventStream({ api: ctx.api });
  chat = ctx.createChatModule({
    api: ctx.api, el: {
      chatList: dom.getElementById("chat-list"),
      chatEmpty: dom.getElementById("chat-empty"),
      chatThread: dom.getElementById("chat-thread"),
      chatTitle: dom.getElementById("chat-title"),
      chatContextMeter: dom.getElementById("chat-context-meter"),
      chatMessages: dom.getElementById("chat-messages"),
      chatInput: dom.getElementById("chat-input"),
      btnSendChat: dom.getElementById("btn-send-chat"),
      btnDeleteChat: dom.getElementById("btn-delete-chat"),
      btnStopChat: dom.getElementById("btn-stop-chat"),
    },
    confirm: (message, options) => confirmDialog.ask(message, options),
    stream,
  });
  chat.wire();
  await chat.refresh();
  await chat.open("c1");
  await chat.open("c2");
  const chatStreams = sources.filter((s) => /chatId=/.test(s.url));
  expect(chatStreams.map((s) => s.url))
    .toEqual(["/api/events?chatId=c1", "/api/events?chatId=c2"]);
  // Exactly one chat stream is live; the first one was closed on switch.
  expect(chatStreams[0].closed).toBeTruthy();
  expect(chatStreams[1].closed).toBeFalsy();
  // The global "chats" channel stream (and only it) stays live.
  expect(sources.filter((s) => !s.closed).map((s) => s.url))
    .toEqual(["/api/events?channel=chats", "/api/events?chatId=c2"]);
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


// -- drag-and-drop reordering --------------------------------------------

function chatItems() {
  return [...dom.getElementById("chat-list").children];
}

function positionCalls() {
  return fetchMock.calls.filter((c) => c.method === "POST"
    && /\/position$/.test(String(c.url)));
}


// -- duplicate-ladder toast notices --------------------------------------
// The ladder subscriptions live in the chat stream wiring
// (chat-stream.js): rare statuses belong in toasts, not the
// transcript or a status line. (Moved here from
// chat-messages.test.js — the tests drive stream subscriptions.)

it("shows toast notices for duplicate ladder events", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // duplicate_warning: the model repeated a call; the turn keeps running.
  streamStub.emit("duplicate_warning", {
    chatId: "c1", command: "ls", intent: "run_command:ls", count: 2,
  });
  expect(acc.toastTexts).toEqual(["Repeated tool call detected: ls"]);
  expect(acc.toastCards[0].hasClass("warning")).toBeTruthy();
  // duplicate_blocked: the call was not executed.
  streamStub.emit("duplicate_blocked", {
    chatId: "c1", command: "ls", intent: "run_command:ls", count: 3,
  });
  expect(acc.toastTexts).toEqual([
    "Repeated tool call detected: ls",
    "Duplicate tool call blocked: ls",
  ]);
  expect(acc.toastCards[1].hasClass("error")).toBeTruthy();
  // Events for another chat are ignored.
  streamStub.emit("duplicate_blocked", {
    chatId: "c2", command: "rm", intent: "run_command:rm", count: 3,
  });
  expect(acc.toastTexts).toHaveLength(2);
});

// -- turn_error delivery: unguarded, names the chat -------------------------
// A turn failure must be seen even when the user is not watching that
// chat: the toast fires regardless of the selection and prefixes the
// message with the chat's title. All OTHER terminal events stay
// selection-guarded (they drive the watched chat's UI state).

it("turn_error for a non-selected chat still toasts, naming the chat", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // c1 is mid-turn (watched); c2's turn fails in the background.
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  streamStub.emit("turn_error", { chatId: "c2", error: "boom" });
  await flush();
  expect(acc.toastTexts).toEqual(["Second: boom"]);
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
  // The watched chat's turn UI is untouched by another chat's failure.
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
});

it("turn_error for an unknown chat falls back to a generic prefix", async () => {
  await setup();
  await chat.refresh();
  streamStub.emit("turn_error", { chatId: "nope", error: "boom" });
  await flush();
  expect(acc.toastTexts).toEqual(["A chat: boom"]);
});

it("turn_error for the selected chat clears the turn UI as before", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  streamStub.emit("turn_error", { chatId: "c1", error: "boom" });
  await flush();
  expect(acc.toastTexts).toEqual(["First: boom"]);
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

it("turn_completed / turn_cancelled for a non-selected chat fire nothing", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  // Guards intact: another chat's completion/cancellation drives no
  // toast and no UI state for the watched chat.
  streamStub.emit("turn_completed", { chatId: "c2" });
  streamStub.emit("turn_cancelled", { chatId: "c2" });
  await flush();
  expect(acc.toastTexts).toEqual([]);
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
});

// -- turn_started placeholder delivery -------------------------------------

it("turn_started shows the placeholder for a remotely-started turn", async () => {
  // A turn the dispatcher spawned (a queued message drained after a
  // completion, a watch-resumed turn) has no local send path: the
  // turn_started event is the only delivery, so it must show the
  // placeholder — the terminal event hides it again.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  const thinking = acc.thinkingNodes;
  expect(thinking).toHaveLength(1);
  expect(thinking[0].textContent).toContain("Thinking...");
  streamStub.emit("turn_completed", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

it("turn_started for another chat does not show the placeholder", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c2" });
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

// -- catalogue events: chat_created / chat_deleted ------------------------
// Creation and deletion are push-driven on the global "chats"
// channel: the handlers patch state.chats in place (no refetch), and
// the initial GET /api/chats happens once per page load (ensureLoaded).

});

run();
