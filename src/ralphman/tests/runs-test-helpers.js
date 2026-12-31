"use strict";

// Shared fixtures and boot helpers for the runs (logs panel) view test
// files (runs-list, runs-transcript). Extracted from the former
// monolithic runs.test.js so every split file boots the panel the same
// way; the fixtures are identical to the originals. setup() and
// setupLive() return their live handles; each module captures them into
// module-level lets so test bodies keep the exact names from the
// monolith.

const { buildDom, installFetch } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

const SAMPLE_RUN = {
id: "20261207-181619-848154",
config: { model: "test-model", max_iterations: 10 },
iterations: [1, 2],
};

const SAMPLE_ITERATION = {
id: "20261207-181619-848154",
iteration: 1,
events: [
  { seq: null, iteration: 1, kind: "iteration_start", step: null,
    payload: { model: "test-model", shell: "Git Bash" }, created: null },
  { seq: null, iteration: 1, kind: "model_message", step: 1,
    payload: { content: "Let me inspect the workspace." }, created: null },
  { seq: null, iteration: 1, kind: "tool_result", step: 1,
    payload: { name: "run_command", command: "ls -la", exit_code: 0,
      result: "exit_code: 0\noutput: file.txt" },
    created: null },
],
system_prompt: "You are Ralph, an autonomous coding agent.",
};

let ctx, dom, fetchMock, runs;

function setup(routes) {
  dom = buildDom(INDEX_HTML);
  ctx = loadClientModules();
  ctx.document = dom;
  // The image route the read_image "View image" affordance opens
  // (log-image.js): a successful stub so wiring tests never fall
  // through to the default 404. Tests that assert on the route's
  // calls find them in fetchMock.calls; installFetch matches the
  // FIRST matching route, so a test-specific answer must be passed
  // here, not pushed after boot.
  const imageRoute = { method: "GET", url: /^\/api\/chat-image\?path=/,
    body: {} };
  fetchMock = installFetch((routes || []).concat([imageRoute]));
  const el = {
    runList: dom.getElementById("run-list"),
    runDetail: dom.getElementById("run-detail"),
    runTitle: dom.getElementById("run-title"),
    runConfig: dom.getElementById("run-config"),
    iterationRail: dom.getElementById("iteration-rail"),
    iterationEvents: dom.getElementById("iteration-events"),
    eventFilter: dom.getElementById("event-filter"),
    eventFilterCount: dom.getElementById("event-filter-count"),
    systemPrompt: dom.getElementById("system-prompt"),
  };
  runs = ctx.createRunsModule({ api: ctx.api, el });
  runs.wire();
  return { ctx, dom, fetchMock, runs };
}

// Per-test hook: restores the fake fetch installed by setup()/setupLive().
// Modules register this inside their describe block via the harness
// afterEach() -- it cannot be registered here at module top level.
function afterEachHook() { if (fetchMock) fetchMock.restore(); }

// The rendered run rows, skipping the transient infinite-scroll
// sentinel (class "run-sentinel") that runs.js shows at the bottom of
// the list while an older chunk is loading.
function runRows() {
  return [...dom.getElementById("run-list").children]
    .filter((li) => !li.hasClass("run-sentinel"));
}


// A catalogue of `count` runs, newest first (the API's order).
function runCatalogue(count) {
  const runs = [];
  for (let i = count - 1; i >= 0; i--) {
    runs.push({
      id: "20261207-" + String(180000 + i).padStart(6, "0") + "-000000",
      iterations: [1],
      modified: i,
    });
  }
  return runs;
}


// A fake EventSource that records instances and lets tests fire events
// on them, mirroring the browser API's surface used by events.js (the
// pattern from health-view.test.js). Installed per-test before any
// stream is created.
function installFakeEventSource() {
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
    fire(type, payload) {
      const event = { data: JSON.stringify(payload) };
      for (const fn of (this.listeners[type] || []).slice()) fn(event);
    }
  };
  return sources;
}

// A setup variant with a fake EventSource and the event stream, so the
// module gets its ``stream`` dep and the channel attaches for real.
// Must be called after setup() (it reuses that boot's dom/ctx).
function setupLive(routes) {
  fetchMock = installFetch(routes || []);
  const sources = installFakeEventSource();
  const stream = ctx.createEventStream({ api: ctx.api });
  runs = ctx.createRunsModule({ api: ctx.api, stream });
  runs.wire();
  return { ctx, dom, fetchMock, runs, sources, stream };
}

module.exports = {
  SAMPLE_RUN, SAMPLE_ITERATION, setup, runRows, runCatalogue,
  installFakeEventSource, setupLive, afterEachHook,
};
