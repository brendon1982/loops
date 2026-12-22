"use strict";


// Tests for chat message rendering: stream-event rendering and
// turn lifecycle, compaction markers, duplicate-ladder system
// lines, and the Stop button's cancel path
// (static/js/chat-messages.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const fs = require("fs");
const path = require("path");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat messages: rendering, bubbles, compaction, meter, markdown", () => {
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
  expect(acc.toastTexts).toEqual(["Turn stopped.", "boom"]);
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

it("routes turn_error to a toast until it is dismissed", async () => {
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
  expect(acc.toastTexts).toEqual(["boom"]);
  // An error toast persists (no auto-fade timer): it stays after the
  // old cancellation-line delay window with no timer fired.
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(acc.toastTexts).toEqual(["boom"]);
  // Sending a new message starts a new turn: the placeholder is back
  // in the thread (the toast stack is untouched by the send).
  dom.getElementById("chat-input").value = "again";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(acc.toastTexts).toEqual(["boom"]);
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

it("shows the thinking indicator on reconnect with a running turn", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  await chat.open("c1");
  // The connection dropped before the turn's events landed and
  // reconnected: the indicator was cleared locally, but the reconnect
  // payload says the turn is still running server-side, so the
  // thinking line must come back (not just the Stop button).
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: true,
    messages: CHAT_C1.messages,
  });
  expect(chat.state.turnRunning).toBeTruthy();
  const thinking = acc.thinkingNodes;
  expect(thinking).toHaveLength(1);
  expect(thinking[0].textContent).toContain("Thinking...");
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
});

it("reconciles messages and turn UI on the reconnect event", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // A turn is in flight: the thinking indicator is showing.
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  // The SSE connection dropped mid-turn and reconnected: the stream
  // refetched the chat and dispatches "reconnect" with the refetched
  // messages (including the turn's messages) and the server's
  // authoritative turnRunning flag.
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: false,
    messages: [
      { seq: 1, role: "user", content: "hello" },
      { seq: 2, role: "assistant", content: "hi there" },
      { seq: 3, role: "user", content: "how are you" },
      { seq: 4, role: "assistant", content: "doing well" },
    ],
  });
  await flush();
  // Messages are re-rendered from the refetch, deduped by seq (the
  // placeholder is ephemeral and is not part of the transcript).
  const messages = messageDivs();
  expect(messages).toHaveLength(4);
  expect(messages[3].textContent).toContain("doing well");
  // The turn UI is reconciled: no running turn clears the indicator,
  // the Stop button and the disabled Send button.
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
  expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
});

it("reconnect with a running turn keeps the turn UI", async () => {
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
  // The turn is still running server-side: the reconnect refetch says
  // so, and the turn UI must stay as-is.
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: true,
    messages: [
      { seq: 1, role: "user", content: "hello" },
      { seq: 2, role: "assistant", content: "hi there" },
      { seq: 3, role: "user", content: "how are you" },
    ],
  });
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
  const thinking = acc.thinkingNodes;
  expect(thinking).toHaveLength(1);
  expect(thinking[0].textContent).toContain("Thinking...");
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

it("reconciles the context meter on the reconnect event", async () => {
  // After a dropped SSE connection the meter must reconcile
  // from the refetched record instead of keeping a stale value.
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // A live event set the meter mid-turn...
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 42000, completionTokens: 0,
    contextWindow: 128000, percent: 33,
  });
  expect(contextMeter().textContent)
    .toBe("Context: 42k / 128k (33%)");
  // ...the connection dropped and reconnected: the reconnect payload
  // carries the refetched record's stored usage, and the meter shows it.
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: false,
    messages: CHAT_C1.messages,
    contextUsage: { promptTokens: 64000, contextWindow: 128000,
                    percent: 50 },
  });
  await flush();
  expect(contextMeter().hidden).toBeFalsy();
  expect(contextMeter().textContent)
    .toBe("Context: 64k / 128k (50%)");
});

it("hides the context meter on reconnect when the record has no usage", async () => {
  // A reconnect for a chat whose stored record carries no usage hides
  // the meter (same discipline as the chat-open path: no ghost values).
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 42000, completionTokens: 0,
    contextWindow: 128000, percent: 33,
  });
  expect(contextMeter().hidden).toBeFalsy();
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: false,
    messages: CHAT_C1.messages,
    contextUsage: null,
  });
  await flush();
  expect(contextMeter().hidden).toBeTruthy();
});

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

it("the Stop button asks the server to cancel the running turn", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
    { method: "POST", url: /\/api\/chats\/c1\/stop$/,
      body: { ok: true, stopping: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  dom.getElementById("btn-stop-chat").click();
  await flush();
  const stops = fetchMock.calls.filter((c) => c.method === "POST"
    && /\/api\/chats\/c1\/stop$/.test(c.url));
  expect(stops).toHaveLength(1);
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


// -- context meter ------------------------------------------------------

function contextMeter() {
  return dom.getElementById("chat-context-meter");
}


});

run();
