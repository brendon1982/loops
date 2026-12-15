"use strict";

// Boots the real main.js entry point against the real index.html and a fake
// fetch, so the registration convention (registry.js) is exercised
// end-to-end: every view module registers itself, main.js iterates the
// registrations to construct, wire, refresh and start intervals, and nav
// switching triggers the onShow refreshes declared in the metadata.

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

// The registration metadata every view module declares (registry.js).
// main.js must turn exactly these into intervals.
const EXPECTED_INTERVALS = [
  { view: "board", ms: 5000, whenActive: true },
  { view: "logs", ms: 10000, whenActive: true },
  // The chat module's own safety-net reconcile timer (chat.js), which
  // predates the registration convention and is not registration metadata.
  { view: "chat", ms: 12000, whenActive: false },
];

describe("main.js wiring", () => {
  let dom, fetchMock;

  function boot() {
    dom = buildDom(INDEX_HTML);
    const ctx = loadClientModules();
    ctx.document = dom;
    ctx.EventSource = FakeEventSource;
    // Record interval registrations instead of scheduling real timers.
    const intervals = [];
    ctx.setInterval = (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; };
    fetchMock = installFetch([
      { method: "GET", url: "/api/chats", body: { chats: [] } },
      { method: "GET", url: "/api/board/features", body: { features: [] } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
      { method: "GET", url: "/api/runs", body: { runs: [] } },
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
    ]);
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    vm.runInContext(mainCode, ctx, { filename: "main.js" });
    return { ctx, intervals };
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

  it("main.js contains no per-view getElementById calls", () => {
    // The registration convention: every view module resolves its own
    // elements, so main.js must not reference any per-view element ids.
    // (The only legitimate lookup is the generic registry-driven one that
    // resolves each registration's viewId for nav.)
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    const lookups = mainCode.match(/getElementById\([^)]*\)/g) || [];
    expect(lookups).toEqual(["getElementById(entry.meta.viewId)"]);
  });

  it("all six views register themselves with viewId and refresh", () => {
    const { ctx } = boot();
    const registry = ctx.getViewRegistry();
    // Array.from (not registry.map) so the array is built in this realm:
    // registry.map would use the vm context's Array.prototype.map and
    // return a cross-realm array that deepStrictEqual rejects.
    const names = Array.from(registry, (e) => e.name).sort();
    expect(names).toEqual(["board", "chat", "events", "health", "logs", "settings"]);
    for (const entry of registry) {
      expect(typeof entry.factory).toBe("function");
      expect(typeof entry.meta.viewId).toBe("string");
      expect(typeof entry.meta.refresh).toBe("function");
    }
    const byName = Object.fromEntries(registry.map((e) => [e.name, e]));
    expect(byName.chat.meta.viewId).toBe("chat-view");
    expect(byName.board.meta.viewId).toBe("board-view");
    expect(byName.logs.meta.viewId).toBe("logs-view");
    expect(byName.settings.meta.viewId).toBe("settings-view");
    expect(byName.health.meta.viewId).toBe("health-view");
  });

  it("registers the periodic intervals declared by the metadata", () => {
    const { intervals } = boot();
    // The exact set of intervals the app must start: board system
    // status 5s (active only), runs 10s (active only), plus the chat
    // module's own 12s reconcile safety net (chat.js, not registration
    // metadata).
    expect(intervals.map((i) => i.ms).sort((a, b) => a - b))
      .toEqual([5000, 10000, 12000]);
    // The whenActive intervals must not run while their view is hidden.
    // Boot shows the chat view, so the board (5s) and runs (10s) timers
    // are the whenActive ones; fire them and assert no extra fetch.
    const before = fetchMock.calls.length;
    for (const { fn, ms } of intervals) {
      if (ms === 5000 || ms === 10000) fn();
    }
    // (The 12s chat reconcile timer is a no-op without a selected chat.)
    // Give any in-flight requests a chance to land.
    return flush().then(() => flush()).then(() => {
      // The whenActive timers were skipped because their views are
      // hidden (the chat view is active at boot).
      const extra = fetchMock.calls.slice(before);
      const urls = extra.map((c) => c.url);
      expect(urls).not.toContain("/api/board/features");
      expect(urls).not.toContain("/api/scheduler/status");
      expect(urls).not.toContain("/api/runs");
    });
  });

  it("nav switching triggers the onShow refreshes from the metadata", async () => {
    boot();
    await flush();
    await flush();
    await flush();
    const count = (url) => fetchMock.calls.filter((c) => c.url === url).length;
    const buttons = dom.querySelectorAll("nav.side-nav button");
    const click = (view) => buttons.find((b) => b.dataset.view === view).click();

    // Boot refreshed settings and chats once each (initial refresh).
    const settingsAtBoot = count("/api/settings");
    const chatsAtBoot = count("/api/chats");
    const featuresAtBoot = count("/api/board/features");

    // Navigating to settings/chat/board refreshes them (onShow metadata).
    click("settings");
    await flush(); await flush();
    expect(count("/api/settings")).toBe(settingsAtBoot + 1);

    click("chat");
    await flush(); await flush();
    expect(count("/api/chats")).toBe(chatsAtBoot + 1);

    click("board");
    await flush(); await flush();
    expect(count("/api/board/features")).toBe(featuresAtBoot + 1);

    // Navigating to logs does not refresh it (no onShow).
    const runsBefore = count("/api/runs");
    click("logs");
    await flush(); await flush();
    expect(count("/api/runs")).toBe(runsBefore);
  });

  it("provides a working cross-view nav seam through deps", async () => {
    // The seam every view module receives through deps: show(view)
    // drives the real nav (view switching + hash), module(name) hands
    // back the constructed view module so one view can open another
    // (e.g. the board opening a chat after an ask-agent action).
    // Capture the deps main.js hands to one factory, then exercise the
    // seam exactly as a view module would.
    const { ctx } = boot();
    await flush(); await flush();
    // Re-register a probe view and re-run main.js's construction: the
    // probe records the deps it received.
    vm.runInContext(`
      registerView("probe", function (deps) {
        __exports.probeDeps = deps;
        return { wire() {}, refresh() {} };
      }, { viewId: "chat-view" });
    `, ctx, { filename: "probe-view.js" });
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    vm.runInContext(mainCode, ctx, { filename: "main.js" });
    const deps = ctx.__exports.probeDeps;
    expect(deps).toBeTruthy();
    expect(typeof deps.nav.show).toBe("function");
    // show() switches to the board view (hash + active state follow).
    deps.nav.show("board");
    expect(ctx.location.hash).toBe("board");
    expect(dom.getElementById("board-view").hidden).toBeFalsy();
    expect(dom.getElementById("chat-view").hidden).toBeTruthy();
    // module() returns the constructed chat module (the board would
    // call .open(chatId) on it after an ask-agent action).
    const chatModule = deps.nav.module("chat");
    expect(chatModule).toBeTruthy();
    expect(typeof chatModule.open).toBe("function");
    expect(typeof chatModule.refresh).toBe("function");
  });

  it("a new view registered at runtime appears in nav and wires correctly", async () => {
    // The regression test for "adding a view is one file": a view that
    // only calls registerView (plus a partial and a nav button in the
    // page) must be constructed, wired, refreshed and navigable without
    // any change to main.js.
    // The partials are already inlined by assembleIndexHtml, so inject
    // into the assembled markup: a dummy view section and a nav button.
    const html = INDEX_HTML
      .replace('<section id="logs-view"',
        '<section id="dummy-view" class="view" hidden></section>\n' +
        '      <section id="logs-view"')
      .replace('<button data-view="logs">Logs</button>',
        '<button data-view="dummy">Dummy</button>\n' +
        '      <button data-view="logs">Logs</button>');
    dom = buildDom(html);
    const ctx = loadClientModules();
    ctx.document = dom;
    ctx.EventSource = FakeEventSource;
    ctx.setInterval = () => 0;
    fetchMock = installFetch([
      { method: "GET", url: "/api/chats", body: { chats: [] } },
      { method: "GET", url: "/api/board/features", body: { features: [] } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
      { method: "GET", url: "/api/runs", body: { runs: [] } },
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
    ]);
    // Register the dummy view before main.js boots, exactly as a new
    // module file would.
    vm.runInContext(`
      registerView("dummy", function (deps) {
        const el = { panel: byId("dummy-view") };
        let wired = false;
        return {
          wire() { wired = true; },
          refresh() { el.panel.textContent = "dummy refreshed"; },
          isWired() { return wired; },
        };
      }, { viewId: "dummy-view", refresh: (mod) => mod.refresh() });
    `, ctx, { filename: "dummy-view.js" });
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    vm.runInContext(mainCode, ctx, { filename: "main.js" });
    await flush();
    await flush();

    // The dummy view was constructed, wired and initially refreshed.
    expect(dom.getElementById("dummy-view").textContent).toBe("dummy refreshed");
    // It appears in the nav (the button came from the page) and clicking
    // it switches to the dummy view.
    const dummyButton = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.dataset.view === "dummy");
    expect(dummyButton).toBeTruthy();
    dummyButton.click();
    expect(dom.getElementById("dummy-view").hidden).toBeFalsy();
    expect(dom.getElementById("chat-view").hidden).toBeTruthy();
  });
});

run();