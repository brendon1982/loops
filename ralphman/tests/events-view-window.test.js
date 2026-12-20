"use strict";

// // Tests for the Events screen's bounded lazy windowing
// (newest at top, older chunks appended at bottom), the refresh
// re-window, and the no-tail-follow scroll contract.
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

describe("Events screen: windowing and scroll", () => {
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

  // -- bounded lazy windowing (newest at top, older appended at bottom) ---

  it("renders only the newest window of a large queue, newest at top", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(250) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    // Only the newest EVENTS_WINDOW_SIZE (100) rows are in the DOM; the
    // full set is retained in state for the append path.
    expect(queueRows()).toHaveLength(100);
    expect(mod.state.queue.allItems).toHaveLength(250);
    expect(mod.state.queue.renderedStart).toBe(0);
    expect(mod.state.queue.renderedCount).toBe(100);
    // Newest-first: seq 250..151 from the top of the list.
    expect(queueRows()[0].textContent).toContain("#250");
    expect(queueRows()[99].textContent).toContain("#151");
  });

  it("scrolling near the bottom appends the older chunk below", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(250) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    const list = dom.getElementById("events-queue-list");
    // Simulate a scrollable list: each row is 60px tall, viewport 100px.
    list._childHeight = 60;
    list.clientHeight = 100;
    // The user scrolled down near the bottom of the loaded window
    // (inside the 600px append margin).
    const before = list.scrollHeight;
    list.scrollTop = list.scrollHeight - 100 - 300;
    await scrollList(list);
    // The chunk append is one frame after the trigger; give it the tick.
    await new Promise((resolve) => setTimeout(resolve, 0));
    // The older 100-row chunk was appended after the last rendered row.
    expect(queueRows()).toHaveLength(200);
    expect(queueRows()[0].textContent).toContain("#250");
    expect(queueRows()[100].textContent).toContain("#150");
    expect(queueRows()[199].textContent).toContain("#51");
    expect(mod.state.queue.renderedCount).toBe(200);
    // Appending grows the content below the viewport: scrollTop and
    // the rows above it are untouched.
    expect(list.scrollHeight).toBe(before + 100 * 60);
    expect(list.scrollTop).toBe(before - 100 - 300);
  });

  it("the append trigger disarms once the history is exhausted", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(150) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    const list = dom.getElementById("events-queue-list");
    list._childHeight = 60;
    list.clientHeight = 100;
    // Append the final older chunk (50 rows: seq 100..1, oldest last).
    list.scrollTop = list.scrollHeight - 100 - 300;
    await scrollList(list);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(queueRows()).toHaveLength(150);
    expect(queueRows()[149].textContent).toContain("#1");
    // History exhausted: the listener was detached, so a further scroll
    // at the bottom triggers nothing.
    const before = list.scrollHeight;
    list.scrollTop = list.scrollHeight - 100 - 300;
    await scrollList(list);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(queueRows()).toHaveLength(150);
    expect(list.scrollHeight).toBe(before);
  });

  it("dead-letter rows are windowed newest-at-top too", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(0) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(150) },
    ]);
    await mod.refresh();
    expect(deadLetterRows()).toHaveLength(100);
    expect(mod.state.deadLetter.renderedStart).toBe(0);
    expect(mod.state.deadLetter.renderedCount).toBe(100);
    expect(deadLetterRows()[0].textContent).toContain("#150");
    expect(deadLetterRows()[99].textContent).toContain("#51");
  });

  it("a refresh re-windows the lists from scratch", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(250) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    const list = dom.getElementById("events-queue-list");
    list._childHeight = 60;
    list.clientHeight = 100;
    list.scrollTop = list.scrollHeight - 100 - 300;
    await scrollList(list);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(queueRows()).toHaveLength(200);
    // Refresh: the window resets to the newest 100 rows, newest first.
    await mod.refresh();
    expect(queueRows()).toHaveLength(100);
    expect(mod.state.queue.renderedStart).toBe(0);
    expect(mod.state.queue.renderedCount).toBe(100);
    expect(queueRows()[0].textContent).toContain("#250");
  });

  // -- no tail-follow ---------------------------------------------------------

  it("a full render leaves the scroll position alone (no pinning)", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(250) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    for (const id of ["events-queue-list", "events-dead-letter-list"]) {
      dom.getElementById(id)._childHeight = 60;
    }
    await mod.refresh();
    // Newest events render at the TOP of the window, so there is no
    // tail-follow pin: scrollTop stays wherever it was.
    const queue = dom.getElementById("events-queue-list");
    expect(queue.scrollHeight).toBe(100 * 60);
    expect(queue.scrollTop).toBe(0);
  });

  it("appending an older chunk preserves the scroll position", async () => {
    setup([
      { method: "GET", url: "/api/events/queue", body: queueFixture(250) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(0) },
    ]);
    await mod.refresh();
    const list = dom.getElementById("events-queue-list");
    list._childHeight = 60;
    list.clientHeight = 100;
    list.scrollTop = list.scrollHeight - 100 - 300;
    await scrollList(list);
    await new Promise((resolve) => setTimeout(resolve, 0));
    // The append grew the content below the viewport; the position is
    // untouched (no re-pin, no delta restore).
    expect(list.scrollTop).toBe(100 * 60 - 100 - 300);
  });
});

run();
