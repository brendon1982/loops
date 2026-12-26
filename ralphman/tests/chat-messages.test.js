"use strict";


// Tests for chat message rendering: stream-event rendering and
// turn lifecycle, and the Stop button's cancel path
// (static/js/chat-messages.js). The reconnect reconciliation
// family lives in chat-messages-reconnect.test.js; the thinking
// placeholder's tail-anchoring tests in chat-thinking.test.js;
// the scroll-guard and ghost-placeholder tests in
// chat-scroll-guard.test.js.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const fs = require("fs");
const path = require("path");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat messages: rendering, turn lifecycle", () => {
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

function thinkingText() {
  const nodes = acc.thinkingNodes;
  return nodes.length > 0 ? nodes[0].textContent : null;
}

it("renders messages as stream events arrive, deduped by seq", async () => {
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
  // The turn's messages arrive one at a time on the event stream.
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "user",
    content: "how are you" });
  streamStub.emit("message", { chatId: "c2", seq: 9, role: "user",
    content: "other chat" });
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "doing well" });
  // A replayed seq is deduped, not appended twice.
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "doing well" });
  // Real transcript bubbles only: the turn's thinking placeholder is
  // still attached (asserted via acc.thinkingNodes elsewhere), so it
  // is filtered out of this count.
  const all = messageDivs();
  const messages = Array.prototype.filter.call(all, (c) =>
    !c.hasClass("chat-message-thinking"));
  expect(messages).toHaveLength(4);
  expect(messages[2].textContent).toContain("how are you");
  expect(messages[3].textContent).toContain("doing well");
});

it("turn lifecycle events drive the Stop button and message line", async () => {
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
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  // turn_cancelled hides the Stop button and reports the cancellation
  // as an info toast; the placeholder leaves the thread.
  streamStub.emit("turn_cancelled", { chatId: "c1" });
  await flush();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
  expect(acc.toastTexts).toEqual(["Turn stopped."]);
  expect(acc.toastCards[0].hasClass("info")).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(chat.state.turnRunning).toBeFalsy();
  // A new turn shows the Stop button again; turn_error reports failure
  // as an error toast carrying the server's message.
  dom.getElementById("chat-input").value = "again";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  streamStub.emit("turn_error", { chatId: "c1", error: "boom" });
  await flush();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
  expect(acc.toastTexts).toEqual(["Turn stopped.", "First: boom"]);
  expect(acc.toastCards[1].hasClass("error")).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(chat.state.turnRunning).toBeFalsy();
});

it("clears the thinking indicator when the turn completes", async () => {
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
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  // The turn finished: the placeholder leaves the thread.
  streamStub.emit("turn_completed", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(chat.state.turnRunning).toBeFalsy();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
});

it("routes turn_error to a persistent toast dismissed via its close button", async () => {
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
  streamStub.emit("turn_error", { chatId: "c1", error: "boom" });
  await flush();
  // The toast names the chat it failed in (the failure surfaces even
  // when the user is not watching this chat).
  expect(acc.toastTexts).toEqual(["First: boom"]);
  // An error toast persists: it schedules NO auto-dismiss timer, so
  // firing the shim drains nothing and the card stays.
  expect(acc.toastTimers.pending()).toBe(0);
  acc.toastTimers.fire();
  expect(acc.toastTexts).toEqual(["First: boom"]);
  // Dismissal is via the close button only.
  acc.toastCards[0].querySelector(".toast-close").click();
  expect(acc.toastTexts).toEqual([]);
  // Sending a new message starts a new turn: the placeholder is back
  // in the thread (the toast stack is untouched by the send).
  dom.getElementById("chat-input").value = "again";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
});

it("restores the thinking indicator when opening a chat with a running turn", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, turnRunning: true } },
  ]);
  await chat.refresh();
  // The fetched record carries the live turn manager's turnRunning
  // flag (decorated server-side): opening the chat must restore the
  // running-turn UI — the thinking line and the Stop button — without
  // any new HTTP call (turn_started never re-fires for an already
  // running turn, so the record is the only delivery).
  await chat.open("c1");
  expect(chat.state.turnRunning).toBeTruthy();
  const thinking = acc.thinkingNodes;
  expect(thinking).toHaveLength(1);
  expect(thinking[0].textContent).toContain("Thinking...");
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
});

it("opening a chat without a running turn shows no placeholder", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, turnRunning: false } },
  ]);
  await chat.refresh();
  // Regression guard for the pre-fix behavior: a chat with no running
  // turn opens with no placeholder and a non-running turn UI.
  await chat.open("c1");
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
});


it("ignores reconnect events for other chats", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("reconnect", {
    chatId: "c2",
    turnRunning: false,
    messages: [{ seq: 1, role: "user", content: "other chat" }],
  });
  await flush();
  // The open chat's messages are untouched.
  const messages = messageDivs();
  expect(messages).toHaveLength(2);
  expect(messages[0].textContent).toContain("hello");
});


it("the Stop button asks the server to cancel the running turn", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
    { method: "POST", url: /\/api\/chats\/c1\/stop$/,
      body: { ok: true, stopping: true } },
    // The one-shot post-stop reconcile refetches the record; the
    // server says the turn is cancelled and the stop flag is set.
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, turnRunning: false, stopFlagged: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  // The turn is running: the placeholder shows and Send is disabled.
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
  dom.getElementById("btn-stop-chat").click();
  await flush();
  await flush();
  const stops = fetchMock.calls.filter((c) => c.method === "POST"
    && /\/api\/chats\/c1\/stop$/.test(c.url));
  expect(stops).toHaveLength(1);
  // The one-shot reconcile refetched the record after the stop POST
  // (the initial open fetch is the first GET of the chat).
  const refetches = fetchMock.calls.filter((c) => c.method === "GET"
    && /\/api\/chats\/c1$/.test(c.url));
  expect(refetches.length >= 2).toBeTruthy();
  // The UI settled without waiting for any SSE event: the placeholder
  // is gone, the turn flag is cleared, and Send is enabled again. The
  // mirrored stop flag stays set (server state), but with nothing
  // running or parked there is nothing left to stop — the button hides.
  expect(chat.state.turnRunning).toBeFalsy();
  expect(chat.state.stopFlagged).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
});

it("stop during a turn gap settles the composer without an SSE event", async () => {
  // The user stops a parked chat (watch pending, no turn running): the
  // server cancels nothing and emits NO terminal event, so the one-shot
  // post-stop reconcile must settle the UI from the chat record alone.
  const chatC1Pending = { ...CHAT_C1, watchPending: true };
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
    { method: "POST", url: /\/api\/chats\/c1\/stop$/,
      body: { ok: true, stopping: true } },
    // The reconcile refetch: no turn running, the flag is set.
    { method: "GET", url: "/api/chats/c1",
      body: { ...chatC1Pending, turnRunning: false,
              stopFlagged: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  dom.getElementById("btn-stop-chat").click();
  await flush();
  await flush();
  // No wedge: no placeholder ever attached (no turn ran), the stop
  // flag mirrored, Send stays enabled (the server accepts and enqueues
  // sends on a flagged chat), and the chat is STILL parked (the stop
  // suppressed only the resume, not the dangling watch) — so the
  // parked-and-flagged re-stop affordance keeps the button visible.
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(chat.state.stopFlagged).toBeTruthy();
  expect(chat.state.watchPending).toBeTruthy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}

});

run();
