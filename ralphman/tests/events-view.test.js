"use strict";

// Tests for the Events screen: the nav button, the
// load-once + Refresh data flow, row rendering (newest at the top),
// the bounded lazy infinite-scroll windowing over a large row set
// (older chunks append at the bottom), the live events-channel flow
// (attach on show / per-key close on leave / queue_event and
// dead_letter_event notifies refetch only the named list / Refresh
// button fallback), and the explicit no-polling contract.
//
// The module under test is static/js/events-view.js (registered as the
// "events" view). The shared windowing logic it reuses lives in
// static/js/window-list.js (extracted from chat-window.js); the chat's
// own windowing behavior is covered by chat.test.js.

const fs = require("fs");
const path = require("path");
const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml, STATIC_JS } = require("./load.js");

// A fake EventSource that records instances and lets tests fire events
// on them, mirroring the browser API's surface used by events.js (the
// pattern from health-view.test.js). Installed per-test before any
// stream is created; the default load.js stub throws on construction.
function installFakeEventSource(ctx) {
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
    // Test helper: fire an event with a JSON payload.
    fire(type, payload) {
      const event = { data: JSON.stringify(payload) };
      for (const fn of (this.listeners[type] || []).slice()) fn(event);
    }
  };
  return sources;
}

const INDEX_HTML = assembleIndexHtml();

// A queue row in the /api/events/queue shape.
function queueRow(seq) {
  return { seq, channel: "board", type: "card_created",
    payload: { type: "card_created", n: seq }, created: 1000 + seq };
}

// A dead-letter row in the /api/events/dead-letter shape.
function deadLetterRow(seq) {
  return { id: seq, consumer: "chat-consumer", seq, channel: "board",
    type: "card_created", payload: { type: "card_created", n: seq },
    attempts: 5, error: "handler failed 5 times", created: 2000 + seq };
}

function queueFixture(count) {
  const rows = [];
  for (let i = 1; i <= count; i++) rows.push(queueRow(i));
  return { rows, cursors: { "watch-dispatcher": count, "chat-consumer": count } };
}

function deadLetterFixture(count) {
  const rows = [];
  for (let i = 1; i <= count; i++) rows.push(deadLetterRow(i));
  return { rows, available: true };
}

describe("Events screen", () => {
  let dom, ctx, mod, fetchCalls, sources;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchCalls = installFetch(routes || [
      { method: "GET", url: "/api/events/queue", body: queueFixture(3) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(1) },
    ]);
    mod = ctx.createEventsViewModule({ api: ctx.api });
    mod.wire();
    // The fake DOM has no layout engine, so the scroll containers start
    // with scrollHeight 0 and never grow on their own. Give each row a
    // 60px height (the same stand-in chat.test.js uses) so the prepend
    // path's scroll-position math is observable in tests.
    for (const id of ["events-queue-list", "events-dead-letter-list"]) {
      dom.getElementById(id)._childHeight = 60;
    }
  }

  // The rendered <li> rows, skipping the empty/error placeholder <li>
  // (class "empty") that renderEmptyItem puts in an empty list.
  function queueRows() {
    return [...dom.getElementById("events-queue-list").children]
      .filter((li) => !li.hasClass("empty"));
  }

  function deadLetterRows() {
    return [...dom.getElementById("events-dead-letter-list").children]
      .filter((li) => !li.hasClass("empty"));
  }

  // The placeholder <li> renderEmptyItem puts in an empty list (the
  // error / empty-state text lives there).
  function placeholder(list) {
    return [...list.children].find((li) => li.hasClass("empty")) || null;
  }

  // Fires a scroll event on a list container and lets the rAF-throttled
  // handler run (the vm context's requestAnimationFrame is a setTimeout
  // stand-in, so a real timer tick must elapse).
  async function scrollList(list) {
    list.dispatchEvent({ type: "scroll" });
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  // -- nav ------------------------------------------------------------------

  it("the side menu has an Events button underneath Logs", () => {
    setup();
    const buttons = dom.querySelectorAll("nav.side-nav button");
    const views = buttons.map((b) => b.dataset.view);
    expect(views).toContain("events");
    expect(views.indexOf("events")).toBe(views.indexOf("logs") + 1);
  });

  it("the nav registry includes the events view with its container id", () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    expect(entry).toBeTruthy();
    expect(entry.meta.viewId).toBe("events-view");
    // Live contract: the boot refresh is the same guarded load-once
    // call as onShow's (state.loaded makes it a no-op after the first
    // fetch), there are no intervals (the live signal replaces polling),
    // and the registration carries the subscribe-when-open lifecycle
    // hooks.
    expect(typeof entry.meta.refresh).toBe("function");
    expect(entry.meta.intervals).toBeUndefined();
    expect(typeof entry.meta.onShow).toBe("function");
    expect(typeof entry.meta.onLeave).toBe("function");
  });

  it("clicking the Events button shows the events view", () => {
    setup();
    // Wire the real nav over the assembled page (the registry supplies
    // the view list, so the events view is navigable without a nav.js
    // change).
    const nav = ctx.createNavModule({
      el: {
        views: Object.fromEntries(ctx.getViewRegistry()
          .map((entry) => [entry.name, dom.getElementById(entry.meta.viewId)])),
        navButtons: dom.querySelectorAll("nav.side-nav button"),
      },
    });
    nav.wire();
    const eventsButton = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.dataset.view === "events");
    expect(eventsButton).toBeTruthy();
    eventsButton.click();
    expect(nav.active()).toBe("events");
    expect(dom.getElementById("events-view").hidden).toBeFalsy();
    expect(dom.getElementById("logs-view").hidden).toBeTruthy();
  });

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

  // -- live SSE: subscribe-when-screen-open ----------------------------------

  // A setup variant with a fake EventSource and the given fetch routes
  // (a route body may be a function to serve fresh data per fetch).
  function setupLive(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    sources = installFakeEventSource(ctx);
    fetchCalls = installFetch(routes || [
      { method: "GET", url: "/api/events/queue", body: queueFixture(3) },
      { method: "GET", url: "/api/events/dead-letter", body: deadLetterFixture(1) },
    ]);
    const stream = ctx.createEventStream({ api: ctx.api });
    mod = ctx.createEventsViewModule({ api: ctx.api, stream });
    mod.wire();
    return stream;
  }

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
