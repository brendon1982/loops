"use strict";

// // Tests for the Events screen's load-once + Refresh data
// flow and the failed-fetch path.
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

describe("Events screen: load-once and refresh", () => {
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

  // -- load-once + refresh ---------------------------------------------------

  it("refresh fetches both endpoints once and renders both lists", async () => {
    setup();
    await mod.refresh();
    const urls = fetchCalls.calls.map((c) => c.url);
    expect(urls).toContain("/api/events/queue");
    expect(urls).toContain("/api/events/dead-letter");
    expect(queueRows()).toHaveLength(3);
    expect(deadLetterRows()).toHaveLength(1);
  });

  it("onShow loads once; a second show does not re-fetch", async () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    entry.meta.onShow(mod);
    await flush();
    expect(fetchCalls.calls).toHaveLength(2);
    entry.meta.onShow(mod);
    await flush();
    expect(fetchCalls.calls).toHaveLength(2);
  });

  it("the Refresh button re-fetches both endpoints", async () => {
    setup();
    await mod.refresh();
    expect(fetchCalls.calls).toHaveLength(2);
    dom.getElementById("btn-refresh-events").click();
    await flush();
    expect(fetchCalls.calls).toHaveLength(4);
    expect(queueRows()).toHaveLength(3);
  });

  it("a failed queue fetch shows the error in the queue list", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", status: 500,
        body: { error: "queue exploded" } },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(1) },
    ]);
    await mod.refresh();
    expect(placeholder(dom.getElementById("events-queue-list")).textContent)
      .toContain("queue exploded");
    expect(deadLetterRows()).toHaveLength(1);
  });
});

run();
