"use strict";

// Boots the real main.js entry point against the real index.html and a fake
// fetch, so the wiring between main.js's `el` map and the modules it creates
// is exercised end-to-end. This catches bugs where main.js forgets to wire a
// DOM element that a module (e.g. settings.js) expects.

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const { loadClientModules, STATIC_JS } = require("./load.js");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const INDEX_HTML = fs.readFileSync(
  path.join(__dirname, "..", "static", "index.html"), "utf-8");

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
    fetchMock = installFetch([
      { method: "GET", url: "/api/goals", body: { goals: [] } },
      { method: "GET", url: "/api/chats", body: { chats: [] } },
      { method: "GET", url: "/api/feeder/status", body: { running: false } },
      { method: "GET", url: /^\/api\/feeder\/log/, body: { offset: 0, text: "" } },
      { method: "GET", url: "/api/runs", body: { runs: [] } },
      { method: "GET", url: "/api/current-loop",
        body: { goal: null, progress: null, loopRunning: false } },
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

  it("every el.* field used by settings.js is wired by main.js", () => {
    // Static cross-check: the settings module reads el.<name> fields; each
    // must appear in main.js's el map, otherwise the settings screen throws
    // at runtime.
    const settingsCode = fs.readFileSync(path.join(STATIC_JS, "settings.js"), "utf-8");
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    const used = new Set();
    const fieldRe = /el\.([A-Za-z][A-Za-z0-9_]*)/g;
    let m;
    while ((m = fieldRe.exec(settingsCode)) !== null) used.add(m[1]);
    const unwired = [];
    for (const name of used) {
      if (!new RegExp("\\b" + name + "\\s*:").test(mainCode)) unwired.push(name);
    }
    expect(unwired).toEqual([]);
  });
});

run();