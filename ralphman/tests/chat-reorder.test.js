"use strict";


// Tests for chat list reordering: drag-and-drop reorder calls
// and the optimistic in-place reorder on drop
// (static/js/chat-list.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat list: drag-and-drop reorder and optimistic reorder", () => {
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

it("chat list items are draggable", async () => {
  await setup();
  await chat.refresh();
  for (const li of chatItems()) {
    expect(li.draggable).toBe(true);
  }
});

it("dragstart records the in-flight drag and sets effectAllowed", async () => {
  await setup();
  await chat.refresh();
  const dataTransfer = {};
  const event = { dataTransfer, preventDefault() {} };
  chatItems()[0].listeners.dragstart[0](event);
  // deepStrictEqual compares prototypes too, and the module runs in a
  // vm context: compare the fields instead of the object identity.
  expect(chat.state.dragging.id).toBe("c1");
  expect(dataTransfer.effectAllowed).toBe("move");
  chatItems()[0].listeners.dragend[0](event);
  expect(chat.state.dragging).toBe(null);
});

it("dragover over another item shows the drop indicator", async () => {
  await setup();
  await chat.refresh();
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  // Hover the lower half of the second item: indicator below it.
  list.listeners.dragover[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  expect(second.hasClass("chat-drop-below")).toBeTruthy();
  expect(first.hasClass("chat-drop-above")).toBeFalsy();
  // Hover the upper half: the indicator moves above the item.
  list.listeners.dragover[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 2,
  });
  expect(second.hasClass("chat-drop-above")).toBeTruthy();
  expect(second.hasClass("chat-drop-below")).toBeFalsy();
  // dragend clears the indicator and the in-flight record.
  first.listeners.dragend[0](dragEvent);
  expect(second.hasClass("chat-drop-above")).toBeFalsy();
  expect(chat.state.dragging).toBe(null);
});

it("dropping on another slot calls reorderChat once with a midpoint", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "POST", url: /\/api\/chats\/c1\/position$/,
      body: { id: "c1", position: 2.5 } },
  ]);
  await chat.refresh();
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  // No API call during the drag itself.
  list.listeners.dragover[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  expect(positionCalls()).toHaveLength(0);
  // Drop below the second item: past the end -> last position + 1.
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  await flush();
  const calls = positionCalls();
  expect(calls).toHaveLength(1);
  expect(JSON.parse(calls[0].options.body)).toEqual({ position: 3 });
  // The indicator is cleared and the drag record is gone.
  expect(second.hasClass("chat-drop-below")).toBeFalsy();
  expect(chat.state.dragging).toBe(null);
});

it("dropping between two chats uses the midpoint position", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "POST", url: /\/api\/chats\/c1\/position$/,
      body: { id: "c1", position: 1.5 } },
  ]);
  await chat.refresh();
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  // Drop above the second item: between c1 (1) and c2 (2) -> 1.5.
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 2,
  });
  await flush();
  const calls = positionCalls();
  expect(calls).toHaveLength(1);
  expect(JSON.parse(calls[0].options.body)).toEqual({ position: 1.5 });
});

it("dropping a chat back in its own slot makes no API call", async () => {
  await setup();
  await chat.refresh();
  const list = dom.getElementById("chat-list");
  const [first] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  // Hover the dragged item itself: no indicator, and the drop is a
  // no-op (no reorder call).
  list.listeners.dragover[0]({
    dataTransfer: {}, preventDefault() {}, target: first,
    clientY: 20,
  });
  expect(first.hasClass("chat-drop-above")).toBeFalsy();
  expect(first.hasClass("chat-drop-below")).toBeFalsy();
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: first,
    clientY: 20,
  });
  await flush();
  expect(positionCalls()).toHaveLength(0);
  expect(chat.state.dragging).toBe(null);
});

it("a failed reorder shows the error and refreshes", async () => {
  let listCalls = 0;
  await setup([
    { method: "GET", url: "/api/chats", body: () => {
      listCalls++;
      return { chats: chatsFixture() };
    } },
    { method: "POST", url: /\/api\/chats\/c1\/position$/,
      status: 400, body: { error: "Position must be a number." } },
  ]);
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  await flush();
  await flush();
  // The failure surfaces as an error-severity toast (the status line
  // below the composer is retired).
  expect(acc.toastTexts).toEqual(["Position must be a number."]);
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
  // The failure path refreshed the catalogue (two list calls total).
  expect(listCalls).toBe(2);
});

// -- optimistic in-place reorder on drop ---------------------------------

it("a successful drop reorders the list optimistically without a refetch", async () => {
  let listCalls = 0;
  await setup([
    { method: "GET", url: "/api/chats", body: () => {
      listCalls++;
      return { chats: chatsFixture() };
    } },
    { method: "POST", url: /\/api\/chats\/c1\/position$/,
      body: { id: "c1", position: 3 } },
  ]);
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  // Drop below the second item: past the end -> position 3. The
  // harness's fake elements have no layout, so the drop indicator
  // defaults to "above" for a low clientY; fire a dragover at the
  // item's lower half (clientY >= 12) so the drop lands below it,
  // exactly as a browser drop on the lower half would.
  list.listeners.dragover[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  expect(second.hasClass("chat-drop-below")).toBeTruthy();
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  await flush();
  // The list re-rendered in the new order immediately, with no stream
  // event and no refetch: the dragging tab does not wait for delivery.
  const items = chatItems();
  expect(items).toHaveLength(2);
  expect(items[0].dataset.chatId).toBe("c2");
  expect(items[1].dataset.chatId).toBe("c1");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
  expect(chat.state.chats.find((c) => c.id === "c1").position).toBe(3);
  expect(listCalls).toBe(1);
});

it("the optimistic update is idempotent with chat_reordered", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "POST", url: /\/api\/chats\/c1\/position$/,
      body: { id: "c1", position: 3 } },
  ]);
  await chat.refresh();
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  // Drop below the second item (see the dragover note in the test
  // above: the harness has no layout, so clientY >= 12 means "below").
  list.listeners.dragover[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  await flush();
  await flush();
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
  // The server's chat_reordered event arrives with the same position
  // (the global channel delivers it cross-tab): applying it again
  // must not corrupt the order.
  streamStub.emit("chat_reordered", { chatId: "c1", position: 3 });
  const items = chatItems();
  expect(items).toHaveLength(2);
  expect(items[0].dataset.chatId).toBe("c2");
  expect(items[1].dataset.chatId).toBe("c1");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
});

it("a failed reorder snaps the list back to the server order", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "POST", url: /\/api\/chats\/c1\/position$/,
      status: 400, body: { error: "Position must be a number." } },
  ]);
  await chat.refresh();
  const list = dom.getElementById("chat-list");
  const [first, second] = chatItems();
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  first.listeners.dragstart[0](dragEvent);
  list.listeners.drop[0]({
    dataTransfer: {}, preventDefault() {}, target: second,
    clientY: 20,
  });
  await flush();
  await flush();
  // The optimistic update never ran (the API rejected the reorder), and
  // the refresh reconciled the list against the server's order.
  const items = chatItems();
  expect(items).toHaveLength(2);
  expect(items[0].dataset.chatId).toBe("c1");
  expect(items[1].dataset.chatId).toBe("c2");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
});

it("chat_reordered reorders the list in place", async () => {
  await setup();
  await chat.refresh();
  // The server moved c2 before c1 and published the new position.
  streamStub.emit("chat_reordered", { chatId: "c2", position: 0.5 });
  const items = chatItems();
  expect(items).toHaveLength(2);
  expect(items[0].dataset.chatId).toBe("c2");
  expect(items[1].dataset.chatId).toBe("c1");
  expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
});

// -- drag-and-drop reordering --------------------------------------------

function chatItems() {
  return [...dom.getElementById("chat-list").children];
}

function positionCalls() {
  return fetchMock.calls.filter((c) => c.method === "POST"
    && /\/position$/.test(String(c.url)));
}


});

run();
