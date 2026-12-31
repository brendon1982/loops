"use strict";


// Tests for the reconnect reconciliation family: the reconnect event's
// turn-UI and context-meter handling (static/js/chat-stream.js's
// "reconnect" handler). Split out of chat-messages.test.js (rendering,
// turn lifecycle, and the Stop cancel path) so every module stays
// under the file-size limit.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat messages: reconnect reconciliation", () => {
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

function contextMeter() {
  return dom.getElementById("chat-context-meter");
}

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
  // so, and the turn UI must stay as-is. A live turn_status event put
  // the placeholder on "Executing tool..."; the refetch carries no
  // turnMode, so the seed falls back to the default ("Thinking...") —
  // the record is authoritative and self-corrects on the next event.
  streamStub.emit("turn_status", { chatId: "c1", mode: "executing" });
  await flush();
  expect(thinkingText()).toContain("Executing tool...");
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

it("reconnect with a running turn re-seeds the mode from the record", async () => {
  // A phase transition missed while the connection was down must not
  // leave a stale label: the refetch carries the manager's mode.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // Locally the placeholder sits on the default "Thinking...".
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(thinkingText()).toContain("Thinking...");
  // The server-side turn actually runs a tool batch: the refetch's
  // record carries turnMode "executing".
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: true,
    turnMode: "executing",
    messages: CHAT_C1.messages,
  });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(thinkingText()).toContain("Executing tool...");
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

});

run();
