"use strict";

// // Tests for the Events screen's explicit no-polling contract:
// the module source owns no connection or timer, and booting the app
// with the events view registered creates no stream.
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

describe("Events screen: no polling", () => {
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

  // -- no polling -------------------------------------------------------------

  it("the module source sets up no EventSource, interval or timeout", () => {
    const source = fs.readFileSync(path.join(STATIC_JS, "events-view.js"), "utf-8");
    // The view never owns a connection or a timer: the SSE stream comes
    // from the shared registry (deps.stream), liveness comes from the
    // queue_event / dead_letter_event notifies, never from polling.
    expect(source).not.toMatch(/new EventSource/);
    expect(source).not.toMatch(/setInterval/);
    expect(source).not.toMatch(/setTimeout/);
    // Subscribe-when-open lifecycle and notify subscriptions, all via
    // the shared stream module.
    expect(source).toMatch(/stream\.attachChannel\("events"\)/);
    expect(source).toMatch(/stream\.closeKey\("channel:events"\)/);
    expect(source).toMatch(/stream\.subscribe\("queue_event"/);
    expect(source).toMatch(/stream\.subscribe\("dead_letter_event"/);
  });

  it("booting the app with the events view registered creates no stream", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(1) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    // The default load.js EventSource throws on construction, so a stray
    // subscription anywhere during boot would surface here.
    await mod.refresh();
    expect(queueRows()).toHaveLength(1);
  });
});

run();
