"use strict";

// // Tests for the Events screen's row rendering: queue and
// dead-letter rows, the unavailable-store degradation, and the
// consumer cursors line.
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

describe("Events screen: row rendering", () => {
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

  // -- row rendering ---------------------------------------------------------

  it("queue rows show seq, channel, type and created", async () => {
    setup();
    await mod.refresh();
    // Newest at the top: the last fixture row (seq 3) renders first.
    const text = queueRows()[0].textContent;
    expect(text).toContain("#3");
    expect(text).toContain("board");
    expect(text).toContain("card_created");
    // formatDate(1001) — the shared format.js helper.
    expect(text).toContain(ctx.formatDate(1003));
  });

  it("clicking a queue row toggles the payload detail", async () => {
    setup();
    await mod.refresh();
    const row = queueRows()[0];
    const detail = row.children[1];
    expect(detail.hidden).toBeTruthy();
    expect(detail.textContent).toContain('"n": 3');
    row.click();
    expect(detail.hidden).toBeFalsy();
    row.click();
    expect(detail.hidden).toBeTruthy();
  });

  it("dead-letter rows show consumer and error summary", async () => {
    setup();
    await mod.refresh();
    const text = deadLetterRows()[0].textContent;
    expect(text).toContain("chat-consumer");
    expect(text).toContain("handler failed 5 times");
    expect(text).toContain("#1");
  });

  it("an unavailable dead-letter store degrades gracefully", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(1) },
      { method: "GET", url: "/api/events/dead-letter",
        body: { rows: [], available: false } },
    ]);
    await mod.refresh();
    expect(placeholder(dom.getElementById("events-dead-letter-list")).textContent)
      .toContain("Dead-letter store not available.");
  });

  it("the consumer cursors line lists every consumer", async () => {
    setup();
    await mod.refresh();
    const cursors = dom.getElementById("events-cursors").textContent;
    expect(cursors).toContain("watch-dispatcher @ 3");
    expect(cursors).toContain("chat-consumer @ 3");
  });
});

run();
