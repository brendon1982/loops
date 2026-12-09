"use strict";

// Boots the real main.js entry point against the real index.html and a fake
// fetch, so the wiring between main.js's `el` map and the modules it creates
// is exercised end-to-end. This catches bugs where main.js forgets to wire a
// DOM element that a module (e.g. settings.js) expects.

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");

// Minimal EventSource stand-in: main.js boots the shared event stream,
// which creates an EventSource lazily on the first subscribe. Tests never
// open a real connection; they only need construction to be harmless.
class FakeEventSource {
  constructor(url) { this.url = url; }
  addEventListener() {}
  close() {}
}
const { loadClientModules, STATIC_JS, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const INDEX_HTML = assembleIndexHtml();

const SETTINGS = {
  model: "gpt-test",
  baseUrl: "http://127.0.0.1:8080/v1",
  maxIterations: 100,
  maxSteps: 250,
  progressSteps: 5,
  commandTimeout: 120,
  maxOutput: 102400,
  interval: 1,
  verbose: true,
};

describe("main.js wiring", () => {
  let dom, fetchMock;

  function boot() {
    dom = buildDom(INDEX_HTML);
    const ctx = loadClientModules();
    ctx.document = dom;
    ctx.EventSource = FakeEventSource;
    fetchMock = installFetch([
      { method: "GET", url: "/api/goals", body: { goals: [] } },
      { method: "GET", url: "/api/chats", body: { chats: [] } },
      { method: "GET", url: "/api/board",
        body: { columns: { backlog: [], todo: [], wip: [], done: [], failed: [] } } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
      { method: "GET", url: "/api/feeder/status", body: { running: false } },
      { method: "GET", url: /^\/api\/feeder\/log/, body: { offset: 0, text: "" } },
      { method: "GET", url: "/api/runs", body: { runs: [] } },
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
    ]);
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    vm.runInContext(mainCode, ctx, { filename: "main.js" });
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("boots without throwing and populates the settings form", async () => {
    boot();
    await flush();
    await flush();
    // The settings screen must render the values the server returned.
    // (Regression: main.js omitted settingProgressSteps from its el map,
    // so settings.js threw "Cannot set properties of null" on the settings
    // screen even though the server sent correct values.)
    expect(dom.getElementById("setting-model").value).toBe("gpt-test");
    expect(dom.getElementById("setting-base-url").value).toBe("http://127.0.0.1:8080/v1");
    expect(dom.getElementById("setting-max-iterations").value).toBe("100");
    expect(dom.getElementById("setting-max-steps").value).toBe("250");
    expect(dom.getElementById("setting-progress-steps").value).toBe("5");
    expect(dom.getElementById("setting-command-timeout").value).toBe("120");
    expect(dom.getElementById("setting-max-output").value).toBe("102400");
    expect(dom.getElementById("setting-interval").value).toBe("1");
    expect(dom.getElementById("setting-verbose").checked).toBe(true);
    expect(dom.getElementById("settings-message").textContent).toBe("");
  });

  it("every element id referenced by main.js exists in index.html", () => {
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    const idRe = /getElementById\("([^"]+)"\)/g;
    let m;
    const missing = [];
    while ((m = idRe.exec(mainCode)) !== null) {
      if (!dom.getElementById(m[1])) missing.push(m[1]);
    }
    expect(missing).toEqual([]);
  });

  it("every el.* field used by settings.js and board.js is wired by main.js", () => {
    // Static cross-check: the settings and board modules read el.<name>
    // fields; each must appear in main.js's el map, otherwise the screen
    // throws at runtime.
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    const used = new Set();
    // Only `el.<name>` at the start of a statement is a deps-el access;
    // local variables named `el` (e.g. `el.type` in event builders) are
    // skipped by the leading-anchor requirement.
    const fieldRe = /^\s*el\.([A-Za-z][A-Za-z0-9_]*)/gm;
    let m;
    for (const file of ["settings.js", "board.js"]) {
      const code = fs.readFileSync(path.join(STATIC_JS, file), "utf-8");
      while ((m = fieldRe.exec(code)) !== null) used.add(m[1]);
    }
    const unwired = [];
    for (const name of used) {
      if (!new RegExp("\\b" + name + "\\s*:").test(mainCode)) unwired.push(name);
    }
    expect(unwired).toEqual([]);
  });
});

run();