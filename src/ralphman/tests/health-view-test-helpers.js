"use strict";

// Shared fixtures and boot helpers for the Health screen test files
// (health-view-nav, health-view-live, health-view-rows,
// health-view-layout). Extracted from the former monolithic
// health-view.test.js so every split file boots the view the same
// way; the fixtures are identical to the originals. setup()/setupLive()
// return their live handles; each module captures them into
// module-level lets so test bodies keep the exact names from the
// monolith.

const fs = require("fs");
const path = require("path");
const { buildDom, installFetch } = require("./harness.js");
const { loadClientModules, assembleIndexHtml, STATIC_JS, STATIC_DIR } = require("./load.js");

// A fake EventSource that records instances and lets tests fire events
// on them, mirroring the browser API's surface used by events.js (the
// pattern from events.test.js). Installed per-test before any stream is
// created; the default load.js stub throws on construction.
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

// A snapshot in the /api/health shape: aggregate status, generation
// time, and one entry per subsystem (status, published_at, stale,
// effective_status, arbitrary data payload).
function healthFixture(overrides) {
  return Object.assign({
    status: "healthy",
    generated_at: 5000,
    subsystems: {
      "watch-dispatcher": {
        status: "healthy",
        published_at: 4997,
        stale_threshold: 120,
        stale: false,
        effective_status: "healthy",
        data: { queue_depth: 3, last_run: "ok" },
      },
      "chat-consumer": {
        status: "degraded",
        published_at: 4990,
        stale_threshold: 120,
        stale: false,
        effective_status: "degraded",
        data: { backlog: 12 },
      },
    },
  }, overrides || {});
}

let dom, ctx, mod, fetchCalls, sources;

function setup(body) {
      dom = buildDom(INDEX_HTML);
      ctx = loadClientModules();
      ctx.document = dom;
      fetchCalls = installFetch([
        { method: "GET", url: "/api/health",
          body: body === undefined ? healthFixture() : body },
      ]);
      mod = ctx.createHealthViewModule({ api: ctx.api });
      mod.wire();
  return { dom, ctx, mod, fetchCalls, sources };
}

function setupLive(body) {
      dom = buildDom(INDEX_HTML);
      ctx = loadClientModules();
      ctx.document = dom;
      sources = installFakeEventSource(ctx);
      fetchCalls = installFetch([
        { method: "GET", url: "/api/health",
          body: body === undefined ? healthFixture() : body },
      ]);
      const stream = ctx.createEventStream({ api: ctx.api });
      mod = ctx.createHealthViewModule({ api: ctx.api, stream });
      mod.wire();
  return { dom, ctx, mod, fetchCalls, sources, stream };
}

// The rendered <li> rows, skipping the empty/error placeholder <li>
// (class "empty") that renderEmptyItem puts in an empty list.
function rows() {
  return [...dom.getElementById("health-list").children]
    .filter((li) => !li.hasClass("empty"));
}

function placeholder(list) {
  return [...list.children].find((li) => li.hasClass("empty")) || null;
}

module.exports = {
  INDEX_HTML, healthFixture, installFakeEventSource,
  setup, setupLive, rows, placeholder,
};
