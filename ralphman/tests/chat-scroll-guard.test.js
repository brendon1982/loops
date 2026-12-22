"use strict";


// Tests for the scroll guard and the thinking-placeholder
// guards: the view stays pinned to the bottom while at the bottom,
// does not move when the user scrolled up, re-attaches the stream
// on refresh, and no re-render grows a ghost placeholder
// (static/js/chat.js scroll wiring, dom.js
// createScrollBottomGuard, static/js/chat-thinking.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat scroll guard: pin-to-bottom behavior", () => {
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

it("keeps the view pinned to the bottom while at the bottom", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // Simulate a scrollable thread: content taller than the viewport,
  // pinned to the bottom. Each appended message bubble is 60px tall,
  // so the fake DOM grows scrollHeight on append like a real browser.
  area.clientHeight = 100;
  area.scrollHeight = 300;
  area.scrollTop = 200;
  area._childHeight = 60;
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "streaming" });
  // The new message grew the content by 60px and the view followed it
  // to the new bottom.
  expect(area.scrollHeight).toBe(360);
  expect(area.scrollTop).toBe(area.scrollHeight);
});

it("does not move the scroll position when the user scrolled up", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // The user scrolled up to read history: far from the bottom.
  area.clientHeight = 100;
  area.scrollHeight = 300;
  area.scrollTop = 50;
  area._childHeight = 60;
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "streaming" });
  // The message is appended (growing the content), but the scroll
  // position is untouched.
  expect(messageDivs()).toHaveLength(3);
  expect(area.scrollHeight).toBe(360);
  expect(area.scrollTop).toBe(50);
});

it("follows a tall message when the view is exactly at the bottom", async () => {
  // Regression test for the stick-to-bottom ordering bug: the
  // stickiness check must run BEFORE the DOM mutation. If it runs
  // after appendChild, the new message's own height (60px, taller than
  // the 40px bottom threshold) pushes the distance-from-bottom past
  // the threshold and the view silently unpins itself.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // Exactly at the bottom, and the incoming message is taller than
  // the stick-to-bottom threshold.
  area.clientHeight = 100;
  area.scrollHeight = 300;
  area.scrollTop = 200;
  area._childHeight = 60;
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "a tall assistant reply" });
  // The view must follow the tall message to the new bottom.
  expect(area.scrollHeight).toBe(360);
  expect(area.scrollTop).toBe(area.scrollHeight);
});

it("scrolls to the bottom when opening a chat even if scrolled up", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  const area = dom.getElementById("chat-messages");
  // A stale scroll position from a previous view: not at the bottom.
  area.clientHeight = 100;
  area.scrollHeight = 300;
  area.scrollTop = 50;
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // Opening a chat always lands at the bottom.
  expect(area.scrollTop).toBe(area.scrollHeight);
});

it("refresh() re-attaches the stream to the selected chat", async () => {
  // Regression: a board interaction replaces the single EventSource
  // with a board channel stream; when the chat view becomes active
  // again (nav.onShow("chat") calls refresh()), the stream must be
  // re-attached to the selected chat so live updates resume without
  // switching chats.
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.attached.length = 0;
  await chat.refresh();
  expect(streamStub.attached).toContain("c1");
});

it("refresh() does not re-attach the chat stream when no chat is selected", async () => {
  await setup();
  await chat.refresh();
  // syncPanels() moves the stream to the global "chats" channel when
  // the selection is cleared; a later refresh with no
  // selection must not re-attach the chat stream.
  streamStub.attached.length = 0;
  await chat.refresh();
  expect(streamStub.attached).toEqual([]);
});

it("the reconciliation net clears turnRunning when the server has no running turn", async () => {
  // Safety net for a missed terminal event (e.g. the server's event bus
  // dropped the subscriber): the UI thinks a turn is running, but the
  // server says it is not. The periodic reconcile must clear the
  // thinking indicator and re-enable Send.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
  // The turn finished server-side but the terminal event never arrived
  // (bus queue drop). The reconcile refetch reports the truth.
  await chat.reconcile();
  await flush();
  const gets = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats/c1");
  // The open refetch plus the reconcile refetch.
  expect(gets.length).toBe(2);
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
});

it("the reconciliation net keeps the turn UI when the server says a turn is running", async () => {
  // Per-fetch fixture: the chat-open refetch reports no running turn
  // (the chat opens idle), while the reconcile refetch reports the turn
  // still running server-side. A single turnRunning:true-for-all route
  // would make the open itself restore the indicator, and the busy-send
  // path (which queues instead of starting a turn) would then clear the
  // line before reconcile ever runs.
  let chatFetches = 0;
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1",
      body: () => {
        chatFetches += 1;
        return chatFetches === 1
          ? CHAT_C1
          : Object.assign({}, CHAT_C1, { turnRunning: true });
      } },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  // The turn is genuinely still running: the reconcile must not touch
  // the turn UI.
  await chat.reconcile();
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
});

it("a bottom-pinned view stays pinned across the first message of a running turn", async () => {
  // The placeholder lives INSIDE the thread, so its height is part of
  // the scrollable content: the turn's first real message must keep a
  // bottom-pinned view pinned (the pre-placeholder bug was a status
  // line below the composer toggling the container's geometry while
  // scrollTop sat untouched).
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // Simulate a scrollable thread pinned to the bottom; every bubble
  // (placeholder included) is 60px tall in the fake DOM.
  area.clientHeight = 100;
  area.scrollHeight = 300;
  area.scrollTop = 200;
  area._childHeight = 60;
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  // The placeholder appended and the view followed it to the new
  // bottom (showThinking scrolls like any other content).
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(area.scrollHeight).toBe(360);
  expect(area.scrollTop).toBe(360);
  // The turn's first real message lands on the bottom-pinned view and
  // keeps it pinned: the pre-append stick decision sees the distance
  // from the bottom (placeholder included) BEFORE the append grows it.
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "thinking done" });
  expect(area.scrollHeight).toBe(420);
  expect(area.scrollTop).toBe(420);
});

it("a re-anchor moves the placeholder without forcing a scroll-up view back", async () => {
  // The scroll-stick contract must survive tail anchoring: a user
  // scrolled up to read history during a running turn gets the
  // placeholder moved to the thread's tail by the append path, but
  // their scroll position is untouched (no forced scrollBottom), and
  // a bottom-pinned view stays pinned.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // Simulate a scrollable thread: each bubble is 60px tall.
  area._childHeight = 60;
  area.clientHeight = 100;
  area.scrollHeight = 300;
  // The user scrolled up: far from the bottom (40px threshold).
  area.scrollTop = 50;
  // The user scrolled up to read history DURING a running turn: the
  // placeholder already shows (a send or turn_started before the
  // scroll-up), and scrolling up never touches it.
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  area.scrollTop = 50;
  const topBefore = area.scrollTop;
  // A turn message arrives while the user reads history.
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "streaming" });
  // The placeholder was moved to the tail (the node is retained: the
  // same object, now last) ...
  const kids = area.children;
  expect(kids[kids.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
  // ... but the scroll position is untouched: no forced scrollBottom.
  // (The re-anchor is scroll-neutral: the node leaves and re-enters
  // the same container, and the append's stick decision did not fire
  // because the view was not at the bottom.)
  expect(area.scrollTop).toBe(topBefore);
  // The same for a bottom-pinned view: the move changes nothing about
  // the pin (the append's stick decision already pinned the new
  // message; the re-anchor adds no scroll of its own).
  area.scrollTop = area.scrollHeight;
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "still streaming" });
  const after = area.children;
  expect(after[after.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
  // The view stays pinned THROUGH the exchange: the append's stick
  // decision pins it to the NEW bottom (the re-anchor is
  // scroll-height-neutral, so that bottom is the appended message's
  // position), and the re-anchor adds no scroll of its own.
  expect(area.scrollTop).toBe(area.scrollHeight);
});

it("the reconciliation net does nothing when no turn is running", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const getsBefore = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats/c1").length;
  await chat.reconcile();
  await flush();
  // No chat is running a turn: the net must not poll the server.
  const getsAfter = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats/c1").length;
  expect(getsAfter).toBe(getsBefore);
  expect(chat.state.turnRunning).toBeFalsy();
});

it("cancelWatch leaves no ghost placeholder in the re-rendered thread", async () => {
  // Regression: a turn ran (the placeholder showed), then completed —
  // hideThinking detached the placeholder but RETAINED its node.
  // "Stop waiting" (cancelWatch) re-renders the returned record with no
  // show/hide call afterwards; re-attaching merely because the node
  // exists grew a permanent "Thinking..." bubble in a chat with no
  // running turn. render() is gated on the module's explicit visible
  // flag instead.
  const cancelled = {
    ...CHAT_C1,
    watchPending: false,
    stopFlagged: false,
    messages: CHAT_C1.messages.concat([
      { seq: 3, role: "assistant", content: "",
        tool_calls: [{ id: "call_w1", type: "function",
                       function: { name: "goal_watch",
                                   arguments: "{}" } }] },
      { seq: 4, role: "tool", tool_call_id: "call_w1",
        content: "Watch cancelled by the user (goal_watch)." },
    ]),
  };
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
    { method: "POST", url: /\/api\/chats\/c1\/cancel-watch$/,
      body: cancelled },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // An idle chat (no running turn, no pending watch): a local send
  // shows the placeholder for the turn it starts.
  dom.getElementById("chat-input").value = "hello";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  // The turn completes and the engine parks it on a watch: the
  // placeholder is hidden — its node detached but RETAINED by the
  // module — and the waiting indicator shows.
  streamStub.emit("turn_completed", { chatId: "c1" });
  streamStub.emit("watch_parked", { chatId: "c1", name: "watch" });
  await flush();
  expect(chat.state.watchPending).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(0);
  // "Stop waiting": cancelWatch re-renders the returned record and
  // calls NO show/hideThinking — the idle chat must not grow a ghost.
  dom.getElementById("btn-cancel-watch").click();
  await flush();
  expect(chat.state.watchPending).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

it("re-rendering an idle chat never grows a thinking placeholder", async () => {
  // The placeholder module is constructed once per chat view; a
  // hidden placeholder's node is detached-but-retained, so every
  // full re-render (renderMessages clears the thread, then
  // thinking.render() runs) is a ghost opportunity. Only an explicit
  // show may attach it — an idle chat re-rendering stays clean.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
  // A full re-render of the idle chat (same record refetched).
  await chat.open("c1");
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
  await chat.open("c1");
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


});

run();
