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

  it("attaching null opens nothing and closes nothing", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attach(null);
    // attach(null) has nothing to attach: the live chat stream stays
    // put (dropping it is closeKey("chat:c1")'s job).
    expect(sources[0].closed).toBeFalsy();
    expect(sources).toHaveLength(1);
    expect(stream.state.streams.has("chat:c1")).toBeTruthy();
  });

  it("attaching a second chat opens an independent stream", () => {
    // Multi-stream registry: each chat key owns its own EventSource.
    // Attaching another chat does NOT close the first stream — views
    // drop a stream explicitly via closeKey().
    setup([
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", messages: [] } },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attach("c2");
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBeFalsy();
    expect(sources[1].url).toBe("/api/events?chatId=c2");
    expect(stream.state.streams.has("chat:c1")).toBeTruthy();
    expect(stream.state.streams.has("chat:c2")).toBeTruthy();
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
    // The fixture record carries no turnMode: the payload normalises
    // it to the default mode (status-modes.js vocabulary).
    expect(reconnects[0].turnMode).toBe("thinking");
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

  it("reconnect payload carries the record's turnMode", async () => {
    // The refetched record carries the running turn's in-flight mode,
    // so the placeholder re-seeds from it after a dropped connection
    // instead of keeping a stale label. An unknown mode normalises to
    // the default (the vocabulary lives in status-modes.js).
    setup([
      { method: "GET", url: "/api/chats/c1",
        body: Object.assign({}, CHAT_C1,
          { turnRunning: true, turnMode: "executing" }) },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    const reconnects = [];
    stream.subscribe("reconnect", (payload) => reconnects.push(payload));
    stream.attach("c1");
    sources[0].fireOpen();
    await flush();
    await flush();
    expect(reconnects).toHaveLength(1);
    expect(reconnects[0].turnMode).toBe("executing");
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

  it("attaching a chat alongside a board channel keeps both live", () => {
    // The registry keys attachments independently: a board channel
    // attach must not replace the chat's EventSource (the old design
    // left the chat deaf to its events), and re-attaching the same
    // chat is a per-key no-op.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attachChannel("board");
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBeFalsy();
    expect(sources[1].url).toBe("/api/events?channel=board");
    // Re-attaching the same chat is a per-key no-op: both streams live.
    stream.attach("c1");
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBeFalsy();
    expect(stream.state.streams.has("chat:c1")).toBeTruthy();
    expect(stream.state.streams.has("channel:board")).toBeTruthy();
  });

  it("two live streams each dispatch their own events", () => {
    // The capability the registry exists for: a chat stream and a
    // channel stream are live at once and each delivers its events.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const chatSeen = [];
    const boardSeen = [];
    stream.subscribe("message", (payload) => chatSeen.push(payload));
    stream.subscribe("card_created", (payload) => boardSeen.push(payload));
    stream.attach("c1");
    stream.attachChannel("board");
    sources[0].fire("message", { chatId: "c1", seq: 1 });
    sources[1].fire("card_created", { id: "g7", title: "Card" });
    expect(chatSeen).toHaveLength(1);
    expect(boardSeen).toHaveLength(1);
    expect(boardSeen[0].id).toBe("g7");
    // The chat event did not reach the channel stream's listeners.
    expect(sources[1].listeners["message"]).toBeFalsy();
  });

  it("closing one stream leaves the other live", () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("chat_reordered", (payload) => seen.push(payload));
    stream.attach("c1");
    stream.attachChannel("chats");
    stream.closeKey("chat:c1");
    expect(sources[0].closed).toBeTruthy();
    expect(sources[1].closed).toBeFalsy();
    expect(stream.state.streams.has("chat:c1")).toBeFalsy();
    expect(stream.state.streams.has("channel:chats")).toBeTruthy();
    // The surviving channel stream still dispatches.
    sources[1].fire("chat_reordered", { chatId: "c1", position: 1.5 });
    expect(seen).toHaveLength(1);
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

  it("board channel re-dispatches each event under the board name", () => {
    // Regression (found by end-to-end browser verification): the server
    // delivers a plain board-channel event under its own name
    // (event: card_moved) with the {type, data} envelope as the payload,
    // while card-/feature- multiplexed base-layer events arrive under
    // the "board" event name wrapped as {channel, type, data}. Board
    // handlers subscribe to "board" only, so without the synthetic
    // dispatch a plain-channel event never reached them and the board
    // never refreshed. The registry must deliver every plain board
    // event under "board" in the same {channel, type, data} shape.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const boardSeen = [];
    const rawSeen = [];
    stream.subscribe("board", (payload) => boardSeen.push(payload));
    stream.subscribe("card_moved", (payload) => rawSeen.push(payload));
    stream.attachChannel("board");
    sources[0].fire("card_moved", { type: "card_moved",
                                    data: { cardId: "g7" } });
    // The raw event name still dispatches too (subscribers per type).
    expect(rawSeen).toHaveLength(1);
    expect(boardSeen).toHaveLength(1);
    expect(boardSeen[0].channel).toBe("board");
    expect(boardSeen[0].type).toBe("card_moved");
    expect(boardSeen[0].data.cardId).toBe("g7");
  });

  it("chats channel does not synthesize board-name dispatches", () => {
    // The synthetic "board" dispatch is board-channel-only: the chats
    // channel carries chat-list events and must not invent a "board"
    // subscriber hit.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const boardSeen = [];
    stream.subscribe("board", (payload) => boardSeen.push(payload));
    stream.attachChannel("chats");
    sources[0].fire("chat_reordered", { chatId: "c1", position: 1.5 });
    expect(boardSeen).toHaveLength(0);
  });

  it("dispatches chat_reordered events on the global chats channel", () => {
    // chat_reordered is published on the global "chats"
    // channel, so the channel stream must register a listener for it
    // and dispatch the parsed payload to subscribers (the chat view's
    // list re-sort depends on this).
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("chat_reordered", (payload) => seen.push(payload));
    stream.attachChannel("chats");
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toBe("/api/events?channel=chats");
    sources[0].fire("chat_reordered", { chatId: "c1", position: 2.5 });
    expect(seen).toHaveLength(1);
    expect(seen[0].chatId).toBe("c1");
    expect(seen[0].position).toBe(2.5);
  });

  it("the chats channel does not register board event listeners", () => {
    // The "chats" channel carries only the chat-list events; board
    // event types must not be wired on it (they are never published
    // there).
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attachChannel("chats");
    expect(sources[0].listeners["chat_reordered"]).toBeTruthy();
    expect(sources[0].listeners["chat_updated"]).toBeTruthy();
    expect(sources[0].listeners["card_created"]).toBeFalsy();
  });

  it("dispatches chat_updated on the global chats channel", () => {
    // Regression: the rename is published on the chat's own channel AND
    // the global "chats" channel, because the list item can be renamed
    // while the single EventSource is attached to the "chats" channel
    // (no chat selected) or a board channel. Without the listener on
    // the chats channel the list only picked the new title up on the
    // next refresh (e.g. re-selecting the chat).
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("chat_updated", (payload) => seen.push(payload));
    stream.attachChannel("chats");
    sources[0].fire("chat_updated", { chatId: "c1", title: "Renamed" });
    expect(seen).toHaveLength(1);
    expect(seen[0].chatId).toBe("c1");
    expect(seen[0].title).toBe("Renamed");
  });

  it("dispatches chat_updated on the board channel", () => {
    // The board channel also carries the chat-list events: the chat
    // view's list is still mounted while a board channel stream is
    // live alongside the chat's own stream, so a rename must reach
    // the list without a switch.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("chat_updated", (payload) => seen.push(payload));
    stream.attachChannel("board");
    sources[0].fire("chat_updated", { chatId: "c1", title: "Renamed" });
    expect(seen).toHaveLength(1);
    expect(seen[0].title).toBe("Renamed");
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

  it("registers a listener for every known chat event type", () => {
    // Regression: context_usage was missing from KNOWN_EVENTS,
    // so no listener was ever attached for it and the chat view's meter
    // subscriber was never fed — the browser silently dropped the frames.
    // Every type the server publishes on the chat stream must be wired.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    const source = sources[0];
    for (const type of ["message", "turn_started", "turn_completed",
                        "turn_cancelled", "turn_error", "turn_status",
                        "duplicate_warning", "duplicate_blocked",
                        "chat_updated", "context_usage",
                        "compaction_recorded", "watch_parked",
                        "subagent_parked", "subagent_resumed",
                        "queued", "queue_removed", "queue_drained",
                        "subagent_message", "subagent_run_status"]) {
      expect(source.listeners[type]).toBeTruthy();
      expect(source.listeners[type].length > 0).toBeTruthy();
    }
  });

  it("dispatches context_usage events on the chat stream", () => {
    // The engine publishes the token usage of every model call as
    // context_usage; the frame must reach subscribers through the real
    // EventSource wiring (regression).
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const seen = [];
    stream.subscribe("context_usage", (payload) => seen.push(payload));
    stream.attach("c1");
    sources[0].fire("context_usage", {
      chatId: "c1", promptTokens: 42000, completionTokens: 300,
      contextWindow: 128000, percent: 33,
    });
    expect(seen).toHaveLength(1);
    expect(seen[0].chatId).toBe("c1");
    expect(seen[0].promptTokens).toBe(42000);
    expect(seen[0].contextWindow).toBe(128000);
  });

  it("reconnect payload carries contextUsage from the refetch", async () => {
    // After a dropped SSE connection the meter must reconcile
    // from the refetched record, so the reconnect payload carries the
    // chat's stored contextUsage alongside messages and turnRunning.
    setup([
      { method: "GET", url: "/api/chats/c1",
        body: Object.assign({}, CHAT_C1, {
          contextUsage: { promptTokens: 42000, contextWindow: 128000,
                          percent: 33 },
        }) },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    const reconnects = [];
    stream.subscribe("reconnect", (payload) => reconnects.push(payload));
    stream.attach("c1");
    sources[0].fireOpen();
    await flush();
    await flush();
    expect(reconnects).toHaveLength(1);
    expect(reconnects[0].contextUsage).toEqual({
      promptTokens: 42000, contextWindow: 128000, percent: 33,
    });
  });

  it("reconnect payload reports null contextUsage when the record has none", async () => {
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    const reconnects = [];
    stream.subscribe("reconnect", (payload) => reconnects.push(payload));
    stream.attach("c1");
    sources[0].fireOpen();
    await flush();
    await flush();
    expect(reconnects).toHaveLength(1);
    expect(reconnects[0].contextUsage).toBeNull();
  });

  it("close() closes every live stream", () => {
    // The pagehide path: close() over the whole registry.
    setup();
    const stream = ctx.createEventStream({ api: ctx.api });
    stream.attach("c1");
    stream.attachChannel("board");
    expect(sources).toHaveLength(2);
    stream.close();
    expect(sources[0].closed).toBeTruthy();
    expect(sources[1].closed).toBeTruthy();
    expect(stream.state.streams.size).toBe(0);
  });
});

run();
