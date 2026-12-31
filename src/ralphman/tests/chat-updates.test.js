"use strict";


// Tests for in-place updates from stream events: chat_updated
// renames (fake DOM, browser DOM, header) and the context meter
// updated from live context_usage frames
// (static/js/chat.js event wiring).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat updates: chat_updated renames the list item and header", () => {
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

it("chat_updated renames the list item title in place", async () => {
  // Deep-copy the fixtures: the chat_updated handler mutates the chat
  // records in state.chats, and the fetch mock hands out the very same
  // objects, so a shared fixture would leak the rename into later tests.
  await setup([
    { method: "GET", url: "/api/chats",
      body: { chats: chatsFixture().map((c) => ({ ...c })) } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
  ]);
  await chat.refresh();
  // The server renamed chat c1 (classifier or chat_rename tool) and
  // published chat_updated on its channel.
  streamStub.emit("chat_updated", { chatId: "c1", title: "Renamed" });
  // The list item's title is updated in place: no full re-render, so
  // the list keeps its DOM nodes (no flicker).
  const items = dom.getElementById("chat-list").children;
  expect(items).toHaveLength(2);
  expect(items[0].find((c) => c.hasClass("chat-item-title")).textContent)
    .toBe("Renamed");
  expect(items[1].find((c) => c.hasClass("chat-item-title")).textContent)
    .toBe("Second");
  // The module's state carries the new title too.
  expect(chat.state.chats[0].title).toBe("Renamed");
  // The tooltip is kept in sync with the in-place rename, without a
  // list re-render.
  expect(items[0].children[0].title).toBe("Renamed");
  expect(items[1].children[0].title).toBe("Second");
});

it("chat_updated renames the list item without throwing in the browser DOM", async () => {
  // The real stream swallows handler exceptions and logs them via
  // console.error (events.js dispatch); the stub mirrors that. The
  // harness's FakeElement is deliberately more permissive than a real
  // browser (it carries test helpers like .find()/.hasClass()), so a
  // handler that calls a method a real Element lacks would pass here
  // and only break in production. To close that gap, every node in
  // the chat list is wrapped in a Proxy whose `get` throws for
  // properties a real Element does not have (find/hasClass/findAll/
  // text/...), so the handler throws exactly as it would in a browser.
  // This test captures the console.error the stream logs and asserts
  // the rename still landed in the DOM.
  await setup([
    { method: "GET", url: "/api/chats",
      body: { chats: chatsFixture().map((c) => ({ ...c })) } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
  ]);
  await chat.refresh();
  // Methods a real Element does not have: calling them on a node
  // returned by a query method must throw, like in a browser.
  const nonElementMethods = new Set([
    "find", "findAll", "hasClass", "text", "fullText",
  ]);
  const strict = (node) => new Proxy(node, {
    get(target, prop) {
      if (typeof prop === "string" && nonElementMethods.has(prop)) {
        throw new TypeError(
          "browser-breaking call: Element has no '" + prop + "'");
      }
      return target[prop];
    },
  });
  const list = dom.getElementById("chat-list");
  const originals = Array.from(list.children);
  list._children = originals.map(strict);
  const errors = [];
  const realError = console.error;
  console.error = (...args) => { errors.push(args); };
  try {
    streamStub.emit("chat_updated", { chatId: "c1", title: "Renamed" });
  } finally {
    console.error = realError;
    list._children = originals;
  }
  // The handler must not have thrown: zero swallowed errors...
  expect(errors).toHaveLength(0);
  // ...and the list item's title must be updated in place.
  const items = dom.getElementById("chat-list").children;
  expect(items[0].find((c) => c.hasClass("chat-item-title")).textContent)
    .toBe("Renamed");
});

it("chat_updated updates the open chat's header title", async () => {
  // Deep-copied fixtures: see the previous test's comment.
  await setup([
    { method: "GET", url: "/api/chats",
      body: { chats: chatsFixture().map((c) => ({ ...c })) } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(dom.getElementById("chat-title").textContent).toBe("First");
  streamStub.emit("chat_updated", { chatId: "c1", title: "Renamed" });
  expect(dom.getElementById("chat-title").textContent).toBe("Renamed");
  // The list item is updated in place as well.
  expect(dom.getElementById("chat-list").children[0]
    .find((c) => c.hasClass("chat-item-title")).textContent)
    .toBe("Renamed");
});

it("chat_updated for another chat leaves the open header alone", async () => {
  // Deep-copied fixtures: see the first chat_updated test's comment.
  await setup([
    { method: "GET", url: "/api/chats",
      body: { chats: chatsFixture().map((c) => ({ ...c })) } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("chat_updated", { chatId: "c2", title: "Other Renamed" });
  // The open chat's header is untouched; only c2's list item changes.
  expect(dom.getElementById("chat-title").textContent).toBe("First");
  expect(dom.getElementById("chat-list").children[1]
    .find((c) => c.hasClass("chat-item-title")).textContent)
    .toBe("Other Renamed");
  expect(dom.getElementById("chat-list").children[0]
    .find((c) => c.hasClass("chat-item-title")).textContent)
    .toBe("First");
  // The open chat's own state is untouched too.
  expect(chat.state.chats[0].title).toBe("First");
});

});

run();
