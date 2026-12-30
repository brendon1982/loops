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
// Records construction and close per URL so tests can assert on which
// SSE streams are live at any point.
let eventSources = [];
class FakeEventSource {
  constructor(url) {
    this.url = url;
    this.closed = false;
    eventSources.push(this);
  }
  addEventListener() {}
  close() { this.closed = true; }
}

function resetEventSources() { eventSources = []; }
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
  // The chat module's own safety-net reconcile timer (chat.js), which
  // predates the registration convention and is not registration metadata.
  { view: "chat", ms: 12000, whenActive: false },
];

describe("main.js wiring", () => {
  let dom, fetchMock;

  // The deps object main.js hands to every view factory (captured by a
  // probe view re-registered before main.js boots, like the nav-seam
  // test below). deps.nav.module(name) returns the constructed view
  // modules, so tests can drive a view's API end-to-end.
  let mainDeps = null;

  function boot() {
    // Boot order matters for the custom-element classes: the modules
    // load FIRST so the shared registry holds the real classes, then
    // buildDom upgrades the markup's custom elements (constructing them
    // while the context's document global is still unset —
    // <stylized-field> defers its build). The fake document is
    // installed afterwards, and a configure pass completes every
    // deferred field build (same seam as settings-test-helpers.js).
    const ctx = loadClientModules();
    dom = buildDom(INDEX_HTML);
    ctx.document = dom;
    ctx.EventSource = FakeEventSource;
    resetEventSources();
    // The configure pass must run BEFORE main.js boots: the settings
    // view populates the fields during its construction.
    for (const field of dom.querySelectorAll("stylized-field")) {
      field.configure();
    }
    // Record interval registrations instead of scheduling real timers.
    const intervals = [];
    ctx.setInterval = (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; };
    fetchMock = installFetch([
      // The list includes c1 so a refresh() while c1 is selected keeps
      // the selection: a chat missing from the list is treated as deleted
      // and its stream closed (chat.js deselect discipline).
      { method: "GET", url: "/api/chats",
        body: { chats: [{ id: "c1", title: "First" }] } },
      { method: "GET", url: "/api/chats/c1",
        body: { id: "c1", title: "First", messages: [] } },
      { method: "GET", url: "/api/board/features", body: { features: [] } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
      { method: "GET", url: "/api/runs", body: { runs: [] } },
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "GET", url: "/api/tool-icons",
        body: { icons: { run_command: "\ud83d\udcbb" } } },
    ]);
    // Capture the deps the real board factory receives (it runs once,
    // during main.js's construction loop). board.js registered its
    // factory with the view registry at load time, so the registry entry
    // (not the createBoardModule global) is what main.js invokes: wrap
    // the entry's factory in place before main.js boots.
    const boardEntry = ctx.getViewRegistry().find((e) => e.name === "board");
    const realBoardFactory = boardEntry.factory;
    boardEntry.factory = function (deps) {
      ctx.__exports.boardDeps = deps;
      return realBoardFactory(deps);
    };
    const mainCode = fs.readFileSync(path.join(STATIC_JS, "main.js"), "utf-8");
    vm.runInContext(mainCode, ctx, { filename: "main.js" });
    // Capture the deps main.js hands to the view factories: the real
    // board factory's deps carry everything the factories receive, so no
    // probe view is needed here.
    mainDeps = ctx.__exports.boardDeps;
    if (!mainDeps) throw new Error("deps capture failed: board factory never ran");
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
    // Post-migration the checkbox state lives on the component's inner
    // control; .value is the component's value API (checkbox → boolean),
    // preserving the "verbose is on" assertion.
    expect(dom.getElementById("setting-verbose").value).toBe(true);
    expect(dom.getElementById("settings-message").textContent).toBe("");
  });

  it("main.js contains no per-view getElementById calls", () => {
    // The registration convention: every view module resolves its own
    // elements, so the boot skeleton must not reference any per-view
    // element ids. (The only legitimate lookup is the generic
    // registry-driven one that resolves each registration's viewId for
    // nav — and since the shared boot helper landed, that lookup lives
    // in app-boot-views.js, not in the entry files at all.)
    for (const file of ["main.js", "control_main.js"]) {
      const code = fs.readFileSync(path.join(STATIC_JS, file), "utf-8");
      const lookups = code.match(/getElementById\([^)]*\)/g) || [];
      expect(lookups).toEqual([]);
      // Both entries delegate the view-registration boot skeleton to
      // the shared helper — neither hand-rolls the construct/wire/nav/
      // refresh/intervals loops.
      expect(code).toContain("createAppBootViewsModule");
    }
    const helperCode = fs.readFileSync(
      path.join(STATIC_JS, "app-boot-views.js"), "utf-8");
    const lookups = helperCode.match(/getElementById\([^)]*\)/g) || [];
    expect(lookups).toEqual(["getElementById(entry.meta.viewId)"]);
  });

  it("all registered views register themselves with viewId and refresh", () => {
    const { ctx } = boot();
    const registry = ctx.getViewRegistry();
    // Array.from (not registry.map) so the array is built in this realm:
    // registry.map would use the vm context's Array.prototype.map and
    // return a cross-realm array that deepStrictEqual rejects.
    // The switcher (workspaces) view is control-plane-only; the
    // workspace UI registers no workspaces entry.
    const names = Array.from(registry, (e) => e.name).sort();
    expect(names).toEqual(["board", "chat", "events", "health",
      "logs", "prompts", "settings"]);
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

  it("registers only the chat module's internal interval, no registration intervals", () => {
    const { intervals } = boot();
    // The exact set of intervals the app must start: no view registers
    // any in its metadata (the board's 5s system-status poll was
    // dropped -- pushed scheduler_status events keep it fresh --), and
    // the chat module's own 12s reconcile safety net (chat.js, not
    // registration metadata) remains. The runs view polls nothing:
    // it follows the live runs channel instead.
    expect(intervals.map((i) => i.ms).sort((a, b) => a - b))
      .toEqual([12000]);
    // No registration-metadata intervals exist, so nothing can fire
    // while a view is hidden; assert booting did not trigger stray
    // background fetches beyond the chat reconcile timer (a no-op
    // without a selected chat).
    const before = fetchMock.calls.length;
    for (const { fn } of intervals) fn();
    // Give any in-flight requests a chance to land.
    return flush().then(() => flush()).then(() => {
      const urls = fetchMock.calls.slice(before).map((c) => c.url);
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

    // Navigating to settings/board refreshes them (onShow metadata).
    click("settings");
    await flush(); await flush();
    expect(count("/api/settings")).toBe(settingsAtBoot + 1);

    // Navigating to chat does NOT refetch: the catalogue is fetched
    // once per page load (initial refresh above) and later changes
    // ride the "chats" channel events (chat_created / chat_deleted /
    // chat_reordered / chat_updated handlers patch in place).
    click("chat");
    await flush(); await flush();
    expect(count("/api/chats")).toBe(chatsAtBoot);

    click("board");
    await flush(); await flush();
    expect(count("/api/board/features")).toBe(featuresAtBoot + 1);

    // Navigating to logs refreshes it (onShow metadata: the runs
    // view refreshes on show so the SSE signal never leaves a stale
    // view, and it attaches the runs channel stream).
    const runsBefore = count("/api/runs");
    click("logs");
    await flush(); await flush();
    expect(count("/api/runs")).toBe(runsBefore + 1);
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
    // Boot order matches boot(): the modules load FIRST so the shared
    // registry holds the real classes, then buildDom upgrades the
    // markup's custom elements (constructing them while the context's
    // document global is still unset — <stylized-field> defers its
    // build). The fake document is installed afterwards, and a
    // configure pass completes every deferred field build.
    const ctx = loadClientModules();
    dom = buildDom(html);
    eventSources = [];
    ctx.document = dom;
    ctx.EventSource = FakeEventSource;
    // Configure pass for the deferred <stylized-field> builds (the
    // page partials include the settings fields); see boot() above.
    for (const field of dom.querySelectorAll("stylized-field")) {
      field.configure();
    }
    ctx.setInterval = () => 0;
    fetchMock = installFetch([
      { method: "GET", url: "/api/chats", body: { chats: [] } },
      { method: "GET", url: "/api/board/features", body: { features: [] } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
      { method: "GET", url: "/api/runs", body: { runs: [] } },
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "GET", url: "/api/tool-icons",
        body: { icons: { run_command: "\ud83d\udcbb" } } },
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

  it("chat and board views hold simultaneous live streams across view switches", async () => {
    // The behavior change the multi-stream registry exists for: with a
    // chat selected, the chat view holds a chat:<id> stream AND the
    // board view holds its permanent channel=board stream. Navigating
    // between views must not drop or re-create either subscription;
    // pagehide closes all of them.
    const bootCtx = boot().ctx;
    await flush(); await flush();
    // Open a chat so the chat view attaches its chat stream, through
    // the constructed module the deps seam hands out.
    const chatModule = mainDeps.nav.module("chat");
    expect(chatModule).toBeTruthy();
    await chatModule.open("c1");
    await flush(); await flush();
    const urls = () => eventSources.map((s) => s.url);
    expect(urls()).toContain("/api/events?chatId=c1");
    expect(urls()).toContain("/api/events?channel=board");
    const chatSource = eventSources.find((s) => s.url === "/api/events?chatId=c1");
    const boardSource = eventSources.find((s) => s.url === "/api/events?channel=board");
    // Switch to the board view and back: neither subscription is
    // dropped or re-created (same live EventSource objects).
    const buttons = dom.querySelectorAll("nav.side-nav button");
    const click = (view) => buttons.find((b) => b.dataset.view === view).click();
    click("board");
    await flush(); await flush();
    click("chat");
    await flush(); await flush();
    expect(chatSource.closed).toBeFalsy();
    expect(boardSource.closed).toBeFalsy();
    expect(eventSources.filter((s) => s.url === "/api/events?chatId=c1"))
      .toHaveLength(1);
    expect(eventSources.filter((s) => s.url === "/api/events?channel=board"))
      .toHaveLength(1);
    // pagehide closes every live stream (the registry close() path).
    for (const handler of (bootCtx.window.listeners.pagehide || [])) handler({});
    expect(chatSource.closed).toBeTruthy();
    expect(boardSource.closed).toBeTruthy();
  });
});

run();