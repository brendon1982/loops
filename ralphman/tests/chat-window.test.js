"use strict";


// Tests for the chat window: lazy windowed transcript
// rendering, chunk prepend on scroll-up, window reset on
// reconnect, and chat switching mid-scroll (static/js/chat-window.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat window: lazy windowed rendering and scroll-up chunks", () => {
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

it("renders only the latest window of a long chat, pinned to the bottom", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // Only the last 100 messages are in the DOM; the full transcript is
  // retained in state for the prepend path.
  expect(messageDivs()).toHaveLength(100);
  expect(chat.state.allMessages).toHaveLength(250);
  expect(chat.state.renderedFrom).toBe(150);
  // The oldest rendered message is seq 151 (window start), the newest
  // is seq 250 — oldest-to-newest within the window.
  expect(messageDivs()[0].textContent).toContain("message 151");
  expect(messageDivs()[99].textContent).toContain("message 250");
  // The view lands at the bottom.
  expect(area.scrollTop).toBe(area.scrollHeight);
});

it("prepends the previous chunk on scroll-up without moving the view", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // Simulate a scrollable thread: each message bubble is 60px tall.
  area._childHeight = 60;
  area.clientHeight = 100;
  // The user scrolled up near the top of the loaded window (inside
  // the 600px prepend margin) but is far from the bottom.
  area.scrollTop = 300;
  const prevHeight = area.scrollHeight;
  await scrollArea(area);
  // The previous 100-message chunk was prepended in order.
  expect(messageDivs()).toHaveLength(200);
  expect(messageDivs()[0].textContent).toContain("message 51");
  expect(chat.state.renderedFrom).toBe(50);
  // The scroll position was restored by delta: the content above the
  // viewport grew by 100*60px and scrollTop grew by the same amount,
  // so the same messages stay under the viewport.
  expect(area.scrollHeight).toBe(prevHeight + 100 * 60);
  expect(area.scrollTop).toBe(300 + 100 * 60);
});

it("repeated scroll-ups load chunks until the oldest message, then stop", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // First prepend: the full previous window (100 messages).
  area.scrollTop = 100;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(200);
  expect(chat.state.renderedFrom).toBe(50);
  // Second prepend: only the remaining 50 messages; the window is
  // exhausted and renderedFrom reaches 0.
  area.scrollTop = 100;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(250);
  expect(messageDivs()[0].textContent).toContain("message 1");
  expect(chat.state.renderedFrom).toBe(0);
  // History exhausted: the scroll listener is detached, so further
  // scrolls do nothing.
  const height = area.scrollHeight;
  area.scrollTop = 0;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(250);
  expect(area.scrollHeight).toBe(height);
});

it("does not prepend while scrolled away from the top", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // Inside the loaded window but beyond the 600px prepend margin.
  area.scrollTop = 2000;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(100);
  expect(chat.state.renderedFrom).toBe(150);
});

it("a live message while scrolled up appends without yanking the view", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // The fake DOM grows scrollHeight only when children are appended
  // (by _childHeight at append time), so setting _childHeight AFTER
  // the render does not retroactively grow it. Recompute it manually
  // so the geometry matches a real browser: 100 messages * 60px.
  area.scrollHeight = 100 * 60;
  // The user is scrolled up reading history (far from the bottom).
  // scrollHeight is 6000, so 300 is far from the bottom
  // (6000 - 300 - 100 >> the 40px stick threshold). The fake DOM does
  // not clamp scrollTop, so the assignment sticks.
  area.scrollTop = 300;
  streamStub.emit("message", { chatId: "c1", seq: 251, role: "assistant",
    content: "streaming" });
  // The new message appends at the bottom; the scroll position is
  // untouched (stick-to-bottom does not fire away from the bottom).
  expect(messageDivs()[100].textContent).toContain("streaming");
  expect(area.scrollTop).toBe(300);
  // Scrolling back down shows it: the retained transcript grew too.
  expect(chat.state.allMessages).toHaveLength(251);
  expect(chat.state.allMessages[250].seq).toBe(251);
});

it("a reconnect refetch resets the window to the latest messages", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // Prepend one chunk so renderedFrom is no longer at the window end.
  area.scrollTop = 100;
  await scrollArea(area);
  expect(chat.state.renderedFrom).toBe(50);
  // The reconnect refetch re-renders the full list: the window resets
  // to the latest 100 and the view re-pins to the bottom.
  const messages = bigChatFixture(250).messages;
  streamStub.emit("reconnect", { chatId: "c1", messages, turnRunning: false });
  expect(messageDivs()).toHaveLength(100);
  expect(chat.state.renderedFrom).toBe(150);
  expect(messageDivs()[0].textContent).toContain("message 151");
  expect(area.scrollTop).toBe(area.scrollHeight);
});

it("switching chats mid-scroll-up leaves no stale chunks", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    { method: "GET", url: "/api/chats/c2", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // Prepend one chunk of c1's history.
  area.scrollTop = 100;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(200);
  // Switch to c2 (2 messages): the thread is rebuilt from scratch.
  dom.getElementById("chat-list").children[1].children[0].click();
  await flush();
  expect(chat.state.selected).toBe("c2");
  expect(messageDivs()).toHaveLength(2);
  expect(chat.state.allMessages).toHaveLength(2);
  expect(chat.state.renderedFrom).toBe(0);
  // The detached scroll listener means a stray scroll event on the
  // new (short) thread cannot prepend anything.
  area.scrollTop = 0;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(2);
});

it("a prepended tool bubble restores its expansion state", async () => {
  const toolMessages = [];
  for (let i = 1; i <= 150; i++) {
    toolMessages.push(i % 2 === 0
      ? { seq: i, role: "user", content: "question " + i }
      : { seq: i, role: "tool", content: "result " + i });
  }
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: toolMessages,
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // Prepend the previous chunk (seqs 1..50 land in the DOM).
  area.scrollTop = 100;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(150);
  // The oldest prepended message is seq 1 (a tool result bubble).
  // The fake DOM does not upgrade custom elements on fragment insert
  // (a real browser would), so upgrade it explicitly here.
  const first = messageDivs()[0];
  const bubble = first.find((c) => c.tagName === "TOOL-BUBBLE");
  expect(bubble).toBeTruthy();
  dom.customElements.upgrade(bubble);
  expect(bubble.expanded).toBeFalsy();
  // Expanding it records the seq in expandedSeqs; the expansion
  // survives a full re-render (reconnect refetch) because the
  // expandedSeqs contract is intact for prepended messages.
  bubble.click();
  expect(bubble.expanded).toBeTruthy();
  expect(chat.state.expandedSeqs.has(1)).toBeTruthy();
  streamStub.emit("reconnect", { chatId: "c1", messages: toolMessages,
    turnRunning: false });
  // The refetch re-renders the latest 100 (seqs 51..150); seq 1 is
  // outside the window, so expand a bubble inside it instead (seq 51,
  // a tool result).
  const inWindow = messageDivs()[0].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  dom.customElements.upgrade(inWindow);
  inWindow.click();
  expect(chat.state.expandedSeqs.has(51)).toBeTruthy();
  // Prepend again: the re-rendered bubble for seq 51 is rebuilt from
  // the retained transcript and restores its expansion.
  area.scrollTop = 100;
  await scrollArea(area);
  const rebuilt = messageDivs()[0].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  expect(rebuilt.expanded).toBeTruthy();
});

it("a prepended message flagged compacted renders its marker", async () => {
  // Pre-cutoff (truncate-mode) rows land outside the initial window:
  // they render through the PREPEND path, which shares buildMessageNode
  // with the append path — so the server's authoritative ``compacted``
  // flag must produce the same marker there too.
  const messages = [];
  for (let i = 1; i <= 150; i++) {
    messages.push({ seq: i, role: i % 2 === 1 ? "user" : "assistant",
      content: "message " + i });
  }
  messages[0].compacted = true;
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200, messages,
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // Seq 1 is outside the initial window (151..150 render); the
  // retained transcript carries the flag.
  expect(messageDivs()).toHaveLength(100);
  expect(chat.state.allMessages[0].compacted).toBe(true);
  const area = dom.getElementById("chat-messages");
  area._childHeight = 60;
  area.clientHeight = 100;
  // Prepend the previous chunk (seqs 1..50 land in the DOM).
  area.scrollTop = 100;
  await scrollArea(area);
  expect(messageDivs()).toHaveLength(150);
  // The prepended seq-1 bubble renders marked, exactly like an
  // appended one; its neighbor (unflagged) carries no marker.
  const first = messageDivs()[0];
  expect(first.hasClass("chat-message-compacted")).toBeTruthy();
  const marker = first.find(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(marker).toBeTruthy();
  expect(marker.textContent).toBe("compacted");
  expect(messageDivs()[1].hasClass("chat-message-compacted"))
    .toBeFalsy();
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


// -- lazy windowed rendering --------------------------------------------
//
// The full transcript stays in state.allMessages, but only the last
// CHAT_WINDOW_SIZE (100) messages are rendered initially; older
// chunks are prepended on scroll-up (rAF-throttled scroll handler,
// chat-window.js) with a scroll-position delta restore. The window
// only grows — no DOM trimming.

// A chat with `count` alternating user/assistant messages, seqs 1..count.
function bigChatFixture(count) {
  const messages = [];
  for (let i = 1; i <= count; i++) {
    messages.push({ seq: i, role: i % 2 === 1 ? "user" : "assistant",
      content: "message " + i });
  }
  return { id: "c1", title: "First", created: 100, updated: 200,
    messages };
}

// Fires a scroll event on the message container and lets the
// rAF-throttled handler run (the vm context's requestAnimationFrame
// is a setTimeout stand-in, so a real timer tick — not the
// setImmediate-based flush() — must elapse).
async function scrollArea(area) {
  area.dispatchEvent({ type: "scroll" });
  await new Promise((resolve) => setTimeout(resolve, 0));
}


});

run();
