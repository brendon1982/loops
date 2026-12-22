"use strict";

// Tests for the chat module's catalogue-event stream plumbing:
// chat_created / chat_deleted on the global "chats" channel
// (static/js/chat-stream.js catalogue wiring). Extracted
// mechanically from chat-stream.test.js so every file stays under
// the line-size limit.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture } =
  require("./chat-test-helpers.js");

describe("Chat stream: catalogue events (chat_created / chat_deleted)", () => {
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

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}

function chatItems() {
  return [...dom.getElementById("chat-list").children];
}

});

run();
