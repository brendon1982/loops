"use strict";


// Tests for the context meter and per-message token readouts in
// the message line: meter rendering/coloring from context_usage
// events and live frames, meter hide-on-unknown, the right-
// aligned usage readout, malformed/absent usage, zero
// cached_tokens, live message events, and API error surfacing
// (static/js/chat-messages.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat readouts: context meter, token usage, API errors", () => {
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

it("renders the context meter from a context_usage event", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // The engine publishes the usage of every model call on the bus.
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 42000, completionTokens: 300,
    contextWindow: 128000, percent: 33,
  });
  expect(contextMeter().hidden).toBeFalsy();
  // Compact formatting: k for thousands, server-computed percent.
  expect(contextMeter().textContent)
    .toBe("Context: 42k / 128k (33%)");
  // Neutral below the warn threshold: no severity class.
  expect(contextMeter().hasClass("warn")).toBeFalsy();
  expect(contextMeter().hasClass("danger")).toBeFalsy();
  // A later event updates the meter in place: the same node is kept
  // (no re-render, no scroll jump).
  const node = contextMeter();
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 96000, completionTokens: 100,
    contextWindow: 128000, percent: 75,
  });
  expect(contextMeter()).toBe(node);
  expect(contextMeter().textContent)
    .toBe("Context: 96k / 128k (75%)");
  // Events for other chats are ignored.
  streamStub.emit("context_usage", {
    chatId: "c2", promptTokens: 1000, completionTokens: 0,
    contextWindow: 128000, percent: 1,
  });
  expect(contextMeter().textContent)
    .toBe("Context: 96k / 128k (75%)");
});


it("updates the meter from a context_usage frame through the real event stream", async () => {
  // Regression: the meter tests above emit via streamStub
  // directly, bypassing events.js — which is why the missing
  // context_usage listener in KNOWN_EVENTS was never caught. This test
  // wires the REAL createEventStream (with a fake EventSource) to the
  // chat module, so a frame delivered to the stream reaches
  // renderContextMeter through the production wiring.
  await setup();
  const sources = [];
  ctx.EventSource = class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.listeners = {};
      this.closed = false;
      sources.push(this);
    }
    addEventListener(type, handler) {
      (this.listeners[type] = this.listeners[type] || []).push(handler);
    }
    close() { this.closed = true; }
    fire(type, payload) {
      const event = { data: JSON.stringify(payload) };
      for (const fn of (this.listeners[type] || []).slice()) fn(event);
    }
  };
  const stream = ctx.createEventStream({ api: ctx.api });
  // The keyed renderer reuses child nodes by _domKey across renders,
  // so this second module would otherwise inherit the first module's
  // <li> nodes — whose click closures drive the FIRST module. Clear
  // the list container so the second module builds fresh nodes with
  // its own closures (test mechanics only; no assertion changes).
  const listContainer = dom.getElementById("chat-list");
  for (const child of [...listContainer.children]) {
    listContainer.removeChild(child);
  }
  chat = ctx.createChatModule({
    api: ctx.api, el: {
      chatList: dom.getElementById("chat-list"),
      chatEmpty: dom.getElementById("chat-empty"),
      chatThread: dom.getElementById("chat-thread"),
      chatTitle: dom.getElementById("chat-title"),
      chatContextMeter: dom.getElementById("chat-context-meter"),
      chatMessages: dom.getElementById("chat-messages"),
      chatInput: dom.getElementById("chat-input"),
      btnSendChat: dom.getElementById("btn-send-chat"),
      btnDeleteChat: dom.getElementById("btn-delete-chat"),
      btnStopChat: dom.getElementById("btn-stop-chat"),
    },
    confirm: (message, options) => confirmDialog.ask(message, options),
    stream,
  });
  chat.wire();
  await chat.refresh();
  // No chat selected yet: the stream attached to the global "chats"
  // channel, so one EventSource already exists.
  expect(sources).toHaveLength(1);
  expect(sources[0].url).toBe("/api/events?channel=chats");
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // Opening the chat opened an independent chat stream; the global
  // "chats" channel stream stays live alongside it (multi-stream
  // registry: attaching never replaces or closes other streams).
  expect(sources).toHaveLength(2);
  expect(sources[0].closed).toBeFalsy();
  expect(sources[1].url).toBe("/api/events?chatId=c1");
  // A context_usage frame arrives on the SSE stream: the meter updates
  // in place, no chat switch needed.
  sources[1].fire("context_usage", {
    chatId: "c1", promptTokens: 42000, completionTokens: 300,
    contextWindow: 128000, percent: 33,
  });
  expect(contextMeter().hidden).toBeFalsy();
  expect(contextMeter().textContent)
    .toBe("Context: 42k / 128k (33%)");
});

it("colours the context meter by threshold", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // 69%: still neutral (below the ~70% warn threshold).
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 88320, completionTokens: 0,
    contextWindow: 128000, percent: 69,
  });
  expect(contextMeter().hasClass("warn")).toBeFalsy();
  expect(contextMeter().hasClass("danger")).toBeFalsy();
  // 70%: amber.
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 89600, completionTokens: 0,
    contextWindow: 128000, percent: 70,
  });
  expect(contextMeter().hasClass("warn")).toBeTruthy();
  expect(contextMeter().hasClass("danger")).toBeFalsy();
  // 85%: red (the danger class replaces the warn one).
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 108800, completionTokens: 0,
    contextWindow: 128000, percent: 85,
  });
  expect(contextMeter().hasClass("danger")).toBeTruthy();
  expect(contextMeter().hasClass("warn")).toBeFalsy();
  // Back below the thresholds: neutral again (no stale class).
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 12800, completionTokens: 0,
    contextWindow: 128000, percent: 10,
  });
  expect(contextMeter().hasClass("warn")).toBeFalsy();
  expect(contextMeter().hasClass("danger")).toBeFalsy();
});

it("renders the context meter from the refetched chat record on open", async () => {
  // The chat record carries the latest stored usage plus the
  // configured window (chat_api.get_chat), so the meter is correct
  // after a refresh or an SSE reconnect, not only after a live event.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: CHAT_C1.messages,
      contextUsage: {
        promptTokens: 42000, completionTokens: 300,
        contextWindow: 128000, percent: 33,
      },
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(contextMeter().hidden).toBeFalsy();
  expect(contextMeter().textContent)
    .toBe("Context: 42k / 128k (33%)");
  // A live event afterwards overrides the reconciled value.
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 64000, completionTokens: 0,
    contextWindow: 128000, percent: 50,
  });
  expect(contextMeter().textContent)
    .toBe("Context: 64k / 128k (50%)");
});

it("hides the context meter when usage is unknown", async () => {
  // A new chat (or an endpoint that omits usage) carries no
  // contextUsage: the meter stays hidden — no zeros, no "0%".
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(contextMeter().hidden).toBeTruthy();
  expect(contextMeter().textContent).toBe("");
  // A usage event shows it; switching to a chat without usage hides
  // it again (no ghost of the previous chat's numbers).
  streamStub.emit("context_usage", {
    chatId: "c1", promptTokens: 42000, completionTokens: 0,
    contextWindow: 128000, percent: 33,
  });
  expect(contextMeter().hidden).toBeFalsy();
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c2", body: {
      id: "c2", title: "Second", created: 300, updated: 400,
      messages: [],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[1].children[0].click();
  await flush();
  expect(contextMeter().hidden).toBeTruthy();
  expect(contextMeter().textContent).toBe("");
});

it("renders a right-aligned token readout on the role line", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "hello" },
        { seq: 2, role: "assistant", content: "hi there",
          usage: {
            prompt_tokens: 5800, completion_tokens: 67,
            total_tokens: 5867,
            prompt_tokens_details: { cached_tokens: 4096 },
          } },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const divs = messageDivs();
  // The readout lives on the role-label line, after the label.
  const line = divs[1].find((node) => node.hasClass("chat-message-role-line"));
  expect(line).toBeTruthy();
  const readout = line.find((node) => node.hasClass("chat-message-usage"));
  expect(readout).toBeTruthy();
  // Compact counts plus the cached suffix (a subset of the prompt).
  expect(readout.textContent).toBe("5.8k in / 67 out \u00b7 4.1k cached");
  // The exact raw numbers are on the tooltip for debugging.
  expect(readout.title).toContain("5800");
  expect(readout.title).toContain("67");
  expect(readout.title).toContain("4096");
  // The user message carries no usage: no readout at all.
  expect(divs[0].find((node) => node.hasClass("chat-message-usage")))
    .toBe(null);
});

it("renders no readout when usage is absent or malformed", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "assistant", content: "old chat, pre-migration" },
        { seq: 2, role: "assistant", content: "garbage",
          usage: { prompt_tokens: "lots", completion_tokens: null } },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // No badge, no zeros, no placeholder — nothing at all.
  expect(usageReadouts()).toHaveLength(0);
  for (const div of messageDivs()) {
    expect(div.textContent).not.toContain("in /");
  }
});

it("omits the cached suffix when cached_tokens is zero", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "assistant", content: "no cache",
          usage: {
            prompt_tokens: 1200, completion_tokens: 34,
            total_tokens: 1234,
            prompt_tokens_details: { cached_tokens: 0 },
          } },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const readouts = usageReadouts();
  expect(readouts).toHaveLength(1);
  expect(readouts[0].textContent).toBe("1.2k in / 34 out");
  expect(readouts[0].textContent).not.toContain("cached");
});

it("renders the readout on live message events identically", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "live", usage: {
      prompt_tokens: 900, completion_tokens: 12,
      total_tokens: 912,
    } });
  const divs = messageDivs();
  const readouts = usageReadouts();
  expect(readouts).toHaveLength(1);
  expect(readouts[0].textContent).toBe("900 in / 12 out");
  // The readout sits on the role line of the live message.
  const line = divs[divs.length - 1]
    .find((node) => node.hasClass("chat-message-role-line"));
  expect(line.find((node) => node.hasClass("chat-message-usage")))
    .toBe(readouts[0]);
});

it("surfaces API errors as toast notices", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", status: 404,
      body: { error: "Chat not found" } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // The open path's failure toast carries the server's message
  // verbatim, with the error severity class.
  expect(acc.toastTexts).toEqual(["Chat not found"]);
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


// -- context meter ------------------------------------------------------

function contextMeter() {
  return dom.getElementById("chat-context-meter");
}


// -- per-message token readout ------------------------------------------

function usageReadouts() {
  const out = [];
  for (const div of messageDivs()) {
    out.push(...div.findAll((node) => node.hasClass("chat-message-usage")));
  }
  return out;
}


});

run();
