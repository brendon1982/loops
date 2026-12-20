"use strict";

// // Tests for the Events screen's client-side filters: the queue
// and dead-letter filter boxes, their counts, Escape-to-clear, and
// filter persistence across refresh.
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
  placeholder, scrollList, queueFixture, deadLetterFixture, deadLetterRow } = helpers;

describe("Events screen: client-side filters", () => {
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

  // -- client-side filters ---------------------------------------------------

  it("the queue filter narrows the list without refetching", async () => {
    setup([
      { method: "GET", url: "/api/events/queue",
        body: { rows: [
          { seq: 1, channel: "board", type: "card_created",
            payload: { n: 1 }, created: 1001 },
          { seq: 2, channel: "chats", type: "message", payload: { n: 2 },
            created: 1002 },
        ], cursors: {} } },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    expect(queueRows()).toHaveLength(2);

    const input = dom.getElementById("events-queue-filter");
    input.value = "chats";
    input.dispatchEvent({ type: "input" });

    // Only the matching row remains; the count is shown beside the box.
    expect(queueRows()).toHaveLength(1);
    expect(queueRows()[0].textContent).toContain("chats");
    expect(dom.getElementById("events-queue-filter-count").textContent)
      .toBe("1 of 2 events");
    // Client-side only: no additional fetch happened.
    expect(fetchCalls.calls.filter((c) => c.url === "/api/events/queue"))
      .toHaveLength(1);
    // The dead-letter list is untouched by the queue filter.
    expect(deadLetterRows()).toHaveLength(0);

    // Escape clears the filter and restores the full set; the box is
    // re-synced from state.
    input.dispatchEvent({ type: "keydown", key: "Escape" });
    expect(queueRows()).toHaveLength(2);
    expect(input.value).toBe("");
    expect(dom.getElementById("events-queue-filter-count").textContent).toBe("");
  });

  it("the queue filter searches the payload and is case-insensitive", async () => {
    setup([
      { method: "GET", url: "/api/events/queue",
        body: { rows: [
          { seq: 1, channel: "board", type: "card_created",
            payload: { title: "Wire nudge" }, created: 1001 },
          { seq: 2, channel: "board", type: "card_moved",
            payload: { column: "done" }, created: 1002 },
        ], cursors: {} } },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    const input = dom.getElementById("events-queue-filter");
    // Payload content matches, regardless of case.
    input.value = "WIRE NUDGE";
    input.dispatchEvent({ type: "input" });
    expect(queueRows()).toHaveLength(1);
    expect(queueRows()[0].textContent).toContain("#1");
    // A non-matching needle shows the filtered-empty placeholder.
    input.value = "nothing here";
    input.dispatchEvent({ type: "input" });
    expect(queueRows()).toHaveLength(0);
    expect(placeholder(dom.getElementById("events-queue-list")).textContent)
      .toContain('No events match "nothing here".');
    expect(dom.getElementById("events-queue-filter-count").textContent)
      .toBe("0 of 2 events");
  });

  it("the dead-letter filter narrows its own list independently", async () => {
    // Both consumers' errors share the phrase "handler failed 5 times";
    // the needle picks out the consumer name to prove the consumer
    // field is searchable and each list filters independently.
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(2) },
      { method: "GET", url: "/api/events/dead-letter",
        body: { rows: [
          deadLetterRow(1),
          { ...deadLetterRow(2), consumer: "pipeline-consumer" },
        ], available: true } },
    ]);
    await mod.refresh();
    expect(deadLetterRows()).toHaveLength(2);

    const input = dom.getElementById("events-dead-letter-filter");
    input.value = "pipeline-consumer";
    input.dispatchEvent({ type: "input" });
    // The dead-letter list narrows; the queue list is untouched.
    expect(deadLetterRows()).toHaveLength(1);
    expect(deadLetterRows()[0].textContent).toContain("pipeline-consumer");
    expect(queueRows()).toHaveLength(2);
    expect(dom.getElementById("events-dead-letter-filter-count").textContent)
      .toBe("1 of 2 events");
    // Queue filter stays empty and its count stays hidden.
    expect(dom.getElementById("events-queue-filter").value).toBe("");
    expect(dom.getElementById("events-queue-filter-count").textContent).toBe("");
  });

  it("a refresh keeps the current filter applied", async () => {
    setup([
      { method: "GET", url: "/api/events/queue",
        body: { rows: [
          { seq: 1, channel: "board", type: "card_created", payload: {},
            created: 1001 },
          { seq: 2, channel: "chats", type: "message", payload: {},
            created: 1002 },
        ], cursors: {} } },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    const input = dom.getElementById("events-queue-filter");
    input.value = "chats";
    input.dispatchEvent({ type: "input" });
    expect(queueRows()).toHaveLength(1);
    // Refresh re-fetches and re-applies the filter to the fresh data.
    await mod.refresh();
    expect(queueRows()).toHaveLength(1);
    expect(queueRows()[0].textContent).toContain("chats");
  });
});

run();
