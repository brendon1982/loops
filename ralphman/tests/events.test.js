"use strict";

// Tests for the shared event stream module (static/js/events.js):
// lazy attach, dispatch by event type, subscribe/unsubscribe, the
// reconnect refetch, and close().

const { describe, it, expect, installFetch, run, flush } = require("./harness.js");
const { loadClientModules } = require("./load.js");

const CHAT_C1 = {
  id: "c1", title: "First", created: 100, updated: 200, turnRunning: false,
  messages: [
    { seq: 1, role: "user", content: "hello" },
    { seq: 2, role: "assistant", content: "hi there" },
  ],
};

describe("Event stream", () => {
  let ctx, fetchMock, sources;

  // A fake EventSource that records instances and lets tests fire events
  // on them, mirroring the browser API's surface used by events.js.
  function installFakeEventSource() {
    sources = [];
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
      // Test helper: fire an event with a JSON payload.
      fire(type, payload) {
        const event = { data: JSON.stringify(payload) };
        for (const fn of (this.listeners[type] || []).slice()) fn(event);
      }
      fireOpen() {
        for (const fn of (this.listeners.open || []).slice()) fn({});
      }
    };
  }

  function setup(routes) {
    sources = [];
    ctx = loadClientModules();
    installFakeEventSource();
    fetchMock = installFetch(routes || [
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
  }

  it("does not open a stream until a chat is attached", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    expect(sources).toHaveLength(0);
  });

  it("opens one EventSource for the attached chat", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toBe("/api/events?chatId=c1");
  });

  it("attaching null closes the stream and opens nothing", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attach(null);
    expect(sources[0].closed).toBeTruthy();
    expect(sources).toHaveLength(1);
  });

  it("switching chats re-creates the stream for the new chat", () => {
    setup([
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", messages: [] } },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attach("c2");
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBeTruthy();
    expect(sources[1].url).toBe("/api/events?chatId=c2");
  });

  it("dispatches parsed event payloads to subscribers", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("message", (payload) => seen.push(payload));
    stream.attach("c1");
    sources[0].fire("message", { chatId: "c1", seq: 3, role: "user",
      content: "hi" });
    expect(seen).toHaveLength(1);
    expect(seen[0].seq).toBe(3);
    expect(seen[0].chatId).toBe("c1");
  });

  it("unsubscribe removes the handler", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    let calls = 0;
    const fn = () => { calls++; };
    stream.subscribe("turn_completed", fn);
    stream.unsubscribe("turn_completed", fn);
    stream.attach("c1");
    sources[0].fire("turn_completed", { chatId: "c1" });
    expect(calls).toBe(0);
  });

  it("a throwing handler does not break dispatch to the others", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    let second = 0;
    stream.subscribe("message", () => { throw new Error("boom"); });
    stream.subscribe("message", () => { second++; });
    stream.attach("c1");
    sources[0].fire("message", { chatId: "c1", seq: 1 });
    expect(second).toBe(1);
  });

  it("refetches the chat and dispatches reconnect on (re)connect", async () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const reconnects = [];
    stream.subscribe("reconnect", (payload) => reconnects.push(payload));
    stream.attach("c1");
    sources[0].fireOpen();
    await flush();
    await flush();
    const gets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats/c1");
    expect(gets).toHaveLength(1);
    expect(reconnects).toHaveLength(1);
    expect(reconnects[0].chatId).toBe("c1");
    expect(reconnects[0].messages).toHaveLength(2);
    // The payload carries the server's authoritative turn state.
    expect(reconnects[0].turnRunning).toBe(false);
  });

  it("reconnect payload reports turnRunning from the refetch", async () => {
    setup([
      { method: "GET", url: "/api/chats/c1",
        body: Object.assign({}, CHAT_C1, { turnRunning: true }) },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    const reconnects = [];
    stream.subscribe("reconnect", (payload) => reconnects.push(payload));
    stream.attach("c1");
    sources[0].fireOpen();
    await flush();
    await flush();
    expect(reconnects).toHaveLength(1);
    expect(reconnects[0].turnRunning).toBe(true);
  });

  it("a failed reconnect refetch is swallowed", async () => {
    setup([
      { method: "GET", url: "/api/chats/c1", status: 404,
        body: { error: "Chat not found" } },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    let reconnects = 0;
    stream.subscribe("reconnect", () => { reconnects++; });
    stream.attach("c1");
    sources[0].fireOpen();
    await flush();
    await flush();
    expect(reconnects).toBe(0);
  });

  it("attaching the same chat after a board channel re-creates the stream", () => {
    // Regression: attachChannel() replaced the chat's EventSource with a
    // board channel stream while state.chatId still pointed at the chat,
    // so attach(<same chat id>) hit the guard and returned without
    // reconnecting — the chat stayed deaf to its events.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attachChannel("board");
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBeTruthy();
    expect(sources[1].url).toBe("/api/events?channel=board");
    // Re-attaching the same chat must recreate the chat stream.
    stream.attach("c1");
    expect(sources).toHaveLength(3);
    expect(sources[1].closed).toBeTruthy();
    expect(sources[2].url).toBe("/api/events?chatId=c1");
  });

  it("attaching the same chat while the chat stream is live is a no-op", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attach("c1");
    expect(sources).toHaveLength(1);
    expect(sources[0].closed).toBeFalsy();
  });

  it("attaching the same channel twice does not re-create the stream", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attachChannel("board");
    stream.attachChannel("board");
    expect(sources).toHaveLength(1);
    expect(sources[0].closed).toBeFalsy();
  });

  it("dispatches chat_updated events on the chat stream", () => {
    // chat_updated is a chat-channel event (published by the shared
    // rename helper); the stream must register a listener for it and
    // dispatch the parsed payload to subscribers.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("chat_updated", (payload) => seen.push(payload));
    stream.attach("c1");
    sources[0].fire("chat_updated", { chatId: "c1", title: "Renamed" });
    expect(seen).toHaveLength(1);
    expect(seen[0].chatId).toBe("c1");
    expect(seen[0].title).toBe("Renamed");
  });

  it("close() closes the stream", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.close();
    expect(sources[0].closed).toBeTruthy();
  });
});

run();
