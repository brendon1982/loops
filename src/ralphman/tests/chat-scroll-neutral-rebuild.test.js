"use strict";


// Tests for the scroll-neutral message-thread rebuild: the periodic
// reconcile net and the SSE reconnect refetch rebuild the thread while
// a turn may be running, and must not move the scroll position of a
// user who scrolled up to read history (a bottom-pinned view still
// lands pinned). Sibling of chat-scroll-guard.test.js (same fake-DOM
// scroll-geometry pattern), split for cohesion: this file owns the
// rebuild-mode scroll contract, that file owns the append-path pin
// behavior and the thinking-placeholder guards.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat scroll-neutral rebuild: reconcile / reconnect", () => {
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

it("a reconcile mid-turn leaves a scrolled-up view where it was", async () => {
  // The reconcile net fires every 12s while a turn runs and rebuilds
  // the thread from the refetch. A user who scrolled up to read
  // history must keep the same content in view: the rebuild is
  // scroll-neutral (distance-from-bottom preserved, clamped to the
  // new scroll extent), never a yank to the bottom.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1",
      body: () => Object.assign({}, CHAT_C1, { turnRunning: true }) },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // A turn is running (reconcile only polls while turnRunning) and the
  // thinking placeholder shows: the rebuild must re-attach it.
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  // Simulate a scrollable thread: every bubble (placeholder included)
  // is 60px tall. The user scrolled up: far from the 40px threshold,
  // and far above the 2-message rebuild window's total height (120px),
  // so the content cannot be clamped to the bottom.
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // 3 children (2 messages + placeholder) = 180px of content.
  area.scrollHeight = 180;
  area.scrollTop = 10; // distance from bottom: 70px
  // The reconcile rebuilds the thread from the refetch. Same window
  // size as before (the window holds the last CHAT_WINDOW_SIZE
  // messages; the placeholder is ephemeral, not transcript), so the
  // content height is unchanged: 2 messages = 120px, plus the
  // re-attached placeholder = 180px.
  await chat.reconcile();
  await flush();
  // The scroll position is untouched: same content still visible.
  expect(area.scrollTop).toBe(10);
  // The placeholder re-attached at the rebuilt window's tail.
  expect(acc.thinkingNodes).toHaveLength(1);
  const kids = area.children;
  expect(kids[kids.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
});

it("a reconcile mid-turn keeps a bottom-pinned view pinned", async () => {
  // Same trigger, bottom-pinned view: after the rebuild the view must
  // land pinned at the bottom (scroll-neutral only means "no forced
  // move"; a pinned view's pinned position IS the bottom).
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1",
      body: () => Object.assign({}, CHAT_C1, { turnRunning: true }) },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  const area = dom.getElementById("chat-messages");
  // A scrollable thread pinned to the bottom: 3 children
  // (2 messages + placeholder) = 180px, viewport 100px, pinned.
  area._childHeight = 60;
  area.clientHeight = 100;
  area.scrollHeight = 180;
  area.scrollTop = 80; // distance from bottom: 0 (pinned)
  await chat.reconcile();
  await flush();
  // The rebuilt window is the same height; the view lands pinned at
  // the bottom.
  expect(area.scrollTop).toBe(area.scrollHeight - area.clientHeight);
  expect(acc.thinkingNodes).toHaveLength(1);
});

it("a reconnect mid-turn leaves a scrolled-up view where it was", async () => {
  // The reconnect refetch rebuilds the thread too; same scroll-neutral
  // contract as reconcile: a scrolled-up view keeps its position and
  // the placeholder re-attaches.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // 3 children = 180px; scrolled up, 70px from the bottom.
  area.scrollHeight = 180;
  area.scrollTop = 10;
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: true,
    messages: CHAT_C1.messages,
  });
  await flush();
  // Scroll-neutral: the position (and therefore the visible content)
  // is untouched; the placeholder re-attached at the tail.
  expect(area.scrollTop).toBe(10);
  const kids = area.children;
  expect(kids[kids.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
});


});

run();