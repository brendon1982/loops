"use strict";

// Shared fixtures and boot helpers for the Events screen test files
// (events-view-nav, events-view-load, events-view-rows,
// events-view-window, events-view-filters, events-view-live,
// events-view-polling). Extracted from the former monolithic
// events-view.test.js so every split file boots the view the same way;
// the fixtures are identical to the originals. setup()/setupLive()
// return their live handles; each module captures them into
// module-level lets so test bodies keep the exact names from the
// monolith.

const { buildDom, installFetch } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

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
  return { dom, ctx, mod, fetchCalls, sources };
}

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
  return { dom, ctx, mod, fetchCalls, sources, stream };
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

module.exports = {
  INDEX_HTML, queueFixture, deadLetterFixture, queueRow, deadLetterRow,
  installFakeEventSource, setup, setupLive, queueRows, deadLetterRows,
  placeholder, scrollList,
};
