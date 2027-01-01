"use strict";


// Tests for the thinking placeholder's tail anchoring: while a turn
// streams, every new message is appended AFTER the placeholder, so the
// bubble must follow the newest content or it is stranded mid-thread
// (static/js/chat-thinking.js reanchor(), chat-messages.js
// appendMessage/renderMessages call sites). Extracted mechanically
// from chat-messages.test.js so every file stays under the line-size
// limit.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat thinking placeholder: tail anchoring", () => {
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

it("the thinking placeholder trails the newest message of a running turn", async () => {
  // The placeholder is anchored at SHOW time only; the turn's messages
  // stream in afterwards and appendMessage appends them AFTER the
  // placeholder node. Every append must re-anchor the placeholder to
  // the thread's tail, or the bubble is stranded mid-thread.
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
  expect(acc.thinkingNodes).toHaveLength(1);
  const kids = messageDivs();
  expect(kids[kids.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
  // Two messages arrive mid-turn: after EACH append the placeholder is
  // the LAST child of #chat-messages (below the newest content).
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "thinking done" });
  let after = messageDivs();
  expect(after[after.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "done here" });
  after = messageDivs();
  expect(after[after.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
  // The transcript itself keeps message order: the placeholder is
  // tail-anchored, not interleaved into the bubble sequence.
  const messages = Array.prototype.filter.call(after, (c) =>
    !c.hasClass("chat-message-thinking"));
  expect(messages).toHaveLength(4);
  expect(messages[2].textContent).toContain("thinking done");
  expect(messages[3].textContent).toContain("done here");
});

it("the thinking placeholder is re-anchored to the tail by a full re-render", async () => {
  // A running turn survives a full re-render (reconnect / reconcile
  // refetch): render() re-attaches the retained node AND re-anchors it
  // to the rebuilt window's tail (the thread was just cleared, so a
  // visible placeholder must always end up as the last child).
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
  expect(acc.thinkingNodes).toHaveLength(1);
  // The SSE connection drops mid-turn and reconnects: the stream
  // refetches and dispatches "reconnect" — a full re-render while the
  // turn is still running server-side.
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: true,
    messages: CHAT_C1.messages.concat([
      { seq: 3, role: "assistant", content: "mid-turn message" },
    ]),
  });
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  const kids = messageDivs();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(kids[kids.length - 1].hasClass("chat-message-thinking")).toBeTruthy();
  // The rebuilt window holds the refetched message plus the placeholder.
  expect(kids).toHaveLength(4);
});

it("an append never attaches a hidden thinking placeholder", async () => {
  // The node is detached-but-retained while hidden: the append path's
  // re-anchor is a no-op, so a hidden placeholder is never attached by
  // a live append (no ghost bubble with no running turn).
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // No turn running: the placeholder has never shown.
  expect(acc.thinkingNodes).toHaveLength(0);
  // A late message event for the idle chat appends without attaching
  // anything (an event the turn would not have produced, but the
  // append path is the same code).
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "unsolicited" });
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(messageDivs()).toHaveLength(3);
});

it("an append never attaches a hidden placeholder that was already shown", async () => {
  // The stronger path: the placeholder showed during a turn and was
  // hidden by the turn's terminal event, so the node is retained but
  // detached. A later append must not re-attach it (the re-anchor is
  // gated on the visible flag, not on the node merely existing).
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
  expect(acc.thinkingNodes).toHaveLength(1);
  // The turn completes: the terminal event hides the placeholder
  // (detached but retained).
  streamStub.emit("turn_completed", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  // A late message event appends without attaching the retained node.
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "post-turn" });
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(messageDivs()[messageDivs().length - 1]
    .hasClass("chat-message-thinking")).toBeFalsy();
});

});

run();
