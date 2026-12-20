"use strict";

// // Tests for the Events screen's live data flow: the
// events-channel SSE lifecycle (attach on show, per-key close on
// leave, queue_event / dead_letter_event notifies refetching only
// the named list, the working Refresh fallback).
//
// Split from the former monolithic events-view.test.js by surface area;
// shared boot/fixtures live in events-view-test-helpers.js. Every test
// moved verbatim.

const fs = require("fs");
const path = require("path");
const { describe, it, expect, flush, run, buildDom, installFetch } = require("./harness.js");
const { loadClientModules, STATIC_JS } = require("./load.js");
const helpers = require("./events-view-test-helpers.js");
const { setup: _setup, setupLive: _setupLive, queueRows, deadLetterRows,
  placeholder, scrollList, queueFixture, deadLetterFixture } = helpers;

describe("Events screen: live data flow", () => {
  // Per-boot handles; the local setup()/setupLive() wrappers capture
  // them so the test bodies keep the exact names from the monolith.
  let dom, ctx, mod, fetchCalls, sources;

  function setup(routes) {
    const h = _setup(routes);
    dom = h.dom; ctx = h.ctx; mod = h.mod;
    fetchCalls = h.fetchCalls; sources = h.sources;
  }

  function setupLive(routes) {
    const h = _setupLive(routes);
    dom = h.dom; ctx = h.ctx; mod = h.mod;
    fetchCalls = h.fetchCalls; sources = h.sources;
    return h.stream;
  }

  // -- live SSE: subscribe-when-screen-open ----------------------------------

  it("onShow attaches the events channel stream; a second show is a no-op", async () => {
    setupLive();
    expect(sources).toHaveLength(0);
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod);
    // Drain the boot refresh before the second show so state.loaded
    // makes it a true no-op (and no fetch chain leaks into the next
    // test's fetchCalls).
    await flush();
    entry.meta.onShow(mod);
    await flush();
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toContain("channel=events");
    expect(fetchCalls.calls).toHaveLength(2);
  });

  it("onLeave closes the events channel stream per-key", async () => {
    setupLive();
    const stream = ctx.createEventStream({ api: ctx.api });
    const mod2 = ctx.createEventsViewModule({ api: ctx.api, stream });
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod2);
    // Drain mod2's boot refresh so its fetch chain cannot leak into
    // the next test's fetchCalls.
    await flush();
    const source = sources[0];
    // Leave drops the stream; a later show opens a fresh one.
    entry.meta.onLeave(mod2);
    expect(source.closed).toBeTruthy();
    expect(stream.state.streams.has("channel:events")).toBeFalsy();
  });

  it("a queue_event notify refetches only the queue list", async () => {
    // The queue body is a function: the first fetch serves the original
    // 3 rows, later ones 4 — proving the notify refetched and re-rendered
    // from fresh data, not a cache. The dead-letter list must stay
    // untouched (exactly one fetch for it).
    let queueCalls = 0;
    setupLive([
      { method: "GET", url: "/api/events/queue",
        body: () => { queueCalls += 1;
          return queueFixture(queueCalls === 1 ? 3 : 4); } },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(1) },
    ]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod);
    await flush();
    expect(queueRows()).toHaveLength(3);
    expect(deadLetterRows()).toHaveLength(1);
    sources[0].fire("queue_event",
                    { list: "queue", seq: 4, channel: "board",
                      type: "card_created" });
    await flush();
    expect(fetchCalls.calls.filter((c) => c.url === "/api/events/queue"))
      .toHaveLength(2);
    expect(fetchCalls.calls.filter((c) => c.url === "/api/events/dead-letter"))
      .toHaveLength(1);
    expect(queueRows()).toHaveLength(4);
    // Newest at the top: the freshly notified event renders first.
    expect(queueRows()[0].textContent).toContain("#4");
  });

  it("a dead_letter_event notify refetches only the dead-letter list", async () => {
    let deadLetterCalls = 0;
    setupLive([
      { method: "GET", url: "/api/events/queue", body: queueFixture(3) },
      { method: "GET", url: "/api/events/dead-letter",
        body: () => { deadLetterCalls += 1;
          return deadLetterFixture(deadLetterCalls === 1 ? 1 : 2); } },
    ]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod);
    await flush();
    expect(deadLetterRows()).toHaveLength(1);
    sources[0].fire("dead_letter_event",
                    { list: "dead_letter", seq: 2, channel: "board",
                      type: "card_created" });
    await flush();
    expect(fetchCalls.calls.filter((c) => c.url === "/api/events/dead-letter"))
      .toHaveLength(2);
    expect(fetchCalls.calls.filter((c) => c.url === "/api/events/queue"))
      .toHaveLength(1);
    expect(deadLetterRows()).toHaveLength(2);
    // Newest at the top: the freshly parked dead letter renders first.
    expect(deadLetterRows()[0].textContent).toContain("#2");
  });

  it("the queue filter never refetches while the stream is attached", async () => {
    setupLive([
      { method: "GET", url: "/api/events/queue",
        body: { rows: [
          { seq: 1, channel: "board", type: "card_created",
            payload: { n: 1 }, created: 1001 },
          { seq: 2, channel: "chats", type: "message", payload: { n: 2 },
            created: 1002 },
        ], cursors: {} } },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod);
    await flush();
    expect(queueRows()).toHaveLength(2);
    const queueFetchesBefore = fetchCalls.calls
      .filter((c) => c.url === "/api/events/queue").length;
    const input = dom.getElementById("events-queue-filter");
    input.value = "chats";
    input.dispatchEvent({ type: "input" });
    expect(queueRows()).toHaveLength(1);
    expect(fetchCalls.calls
      .filter((c) => c.url === "/api/events/queue"))
      .toHaveLength(queueFetchesBefore);
  });

  it("the Refresh button still works while the stream is attached", async () => {
    const stream = setupLive();
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod);
    await flush();
    expect(sources).toHaveLength(1);
    expect(stream.state.streams.has("channel:events")).toBeTruthy();
    const before = fetchCalls.calls.length;
    dom.getElementById("btn-refresh-events").click();
    await flush();
    // Exactly two additional fetches: the button re-fetches both lists
    // as the manual fallback alongside the live signal path.
    expect(fetchCalls.calls.length).toBe(before + 2);
    // The manual fallback never disturbs the attached stream.
    expect(sources[0].closed).toBeFalsy();
    expect(stream.state.streams.has("channel:events")).toBeTruthy();
  });
});

run();
