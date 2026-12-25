"use strict";

// Tests for the workspace switcher flyout (static/js/workspace-switcher.js):
// when /api/status reports a control-plane URL and the control plane
// has peers, a chevron trigger appears next to the header title and its
// popover lists the peers; a peers_updated stream frame replaces the
// rows wholesale. Every failure path (no control plane, empty peers,
// failed peers fetch) leaves the header exactly as it is today.
//
// The server side (/api/status, the control plane's peers GET and SSE
// stream) is covered by the Python tests; here only the client wiring
// is exercised.

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

const CP_BASE = "http://127.0.0.1:8100";
const CP_URL = CP_BASE + "/api/workspaces/entry-abc";

// A status payload in the /api/status shape (server-side: ralphman/status_api.py).
function status(overrides) {
  return Object.assign({
    workspace_directory: "C:\\ws\\alpha",
    data_directory: "C:\\ws\\alpha-data",
    instance: "alpha",
    host: "127.0.0.1",
    port: 8001,
    control_plane: CP_URL,
  }, overrides);
}

// A peers payload in the control plane's {peers: [...]} shape
// (server-side: ralphman/registry/routes.py).
const PEERS = { peers: [
  { id: "peer-b", name: "beta", port: 8002, running: true },
  { id: "peer-c", name: "gamma", port: 8003, running: false },
] };

describe("workspace switcher", () => {
  let dom, ctx, fetchMock, sources;

  // Minimal EventSource stand-in: records construction (url) and lets
  // tests fire SSE frames at the module's listeners.
  function FakeEventSource() {
    return class {
      constructor(url) {
        this.url = url;
        this.listeners = {};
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
  }

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    sources = [];
    ctx.EventSource = FakeEventSource();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  function boot(extraRoutes) {
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
      { method: "GET", url: CP_URL + "/peers", body: PEERS },
    ].concat(extraRoutes || []));
    return ctx.createWorkspaceSwitcherModule({ api: ctx.api }).boot();
  }

  // The fake DOM's `children` is an HTMLCollection (no Array
  // methods), so lookups go through the shim's find() walker.
  function triggerButton() {
    return dom.querySelector("header").find(
      (c) => c.hasClass("workspace-switcher-trigger"));
  }

  function flyout() {
    return dom.querySelector("header").find(
      (c) => c.hasClass("workspace-switcher-flyout"));
  }

  function rows() {
    const panel = flyout();
    return panel ? panel.querySelectorAll(".workspace-switcher-row") : [];
  }

  it("adds no button when control_plane is null (standalone launch)", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status({ control_plane: null }) },
    ]);
    await ctx.createWorkspaceSwitcherModule({ api: ctx.api }).boot();
    await flush();
    expect(triggerButton()).toBeFalsy();
    expect(flyout()).toBeFalsy();
    // No stream is opened for a standalone launch.
    expect(sources).toHaveLength(0);
  });

  it("adds no button when the peers list is empty (solo workspace)", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
      { method: "GET", url: CP_URL + "/peers", body: { peers: [] } },
    ]);
    await ctx.createWorkspaceSwitcherModule({ api: ctx.api }).boot();
    await flush();
    expect(triggerButton()).toBeFalsy();
    // A solo workspace gets no stream either.
    expect(sources).toHaveLength(0);
  });

  it("leaves the header static when the peers fetch fails", async () => {
    setup();
    // The peers route is absent -> 404 -> ok: false.
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
    ]);
    await ctx.createWorkspaceSwitcherModule({ api: ctx.api }).boot();
    await flush();
    expect(triggerButton()).toBeFalsy();
    expect(flyout()).toBeFalsy();
    expect(sources).toHaveLength(0);
  });

  it("renders the chevron trigger next to the title from the peers payload", async () => {
    setup();
    await boot();
    await flush();
    const header = dom.querySelector("header");
    const title = dom.getElementById("app-title");
    const trigger = triggerButton();
    expect(trigger).toBeTruthy();
    // The trigger sits directly after the title, and carries the
    // icon-only shared sizing plus title + aria-label (the svg is
    // aria-hidden and carries no accessible name).
    expect(title.nextSibling).toBe(trigger);
    // The trigger is a plain clickable icon (the chat three-dots
    // idiom), not an icon button.
    expect(trigger.tagName).toBe("SPAN");
    expect(trigger.hasClass("icon-only")).toBe(false);
    expect(trigger.hasClass("workspace-switcher-trigger")).toBe(true);
    expect(trigger.title).toBe("Switch workspace");
    expect(trigger.attributes["aria-label"]).toBe("Switch workspace");
    // The icon markup landed via innerHTML (not a text child).
    expect(trigger.find((c) => c.tagName === "SVG")).toBeTruthy();
    expect(trigger.textContent).toBe("");
    // The instance indicator is untouched.
    expect(dom.getElementById("instance-indicator")).toBeTruthy();
  });

  it("toggles a hidden flyout listing the peers on trigger click", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    expect(panel).toBeTruthy();
    expect(panel.hasClass("popover")).toBe(true);
    expect(panel.hidden).toBe(true);
    triggerButton().click();
    expect(panel.hidden).toBe(false);
    // One row per peer, in payload order, each showing its name.
    const list = rows();
    expect(list).toHaveLength(2);
    expect(list[0].querySelector(".workspace-switcher-name").textContent).toBe("beta");
    expect(list[1].querySelector(".workspace-switcher-name").textContent).toBe("gamma");
    triggerButton().click();
    expect(panel.hidden).toBe(true);
  });

  it("shows the stopped marker only for peers that are not running", async () => {
    setup();
    await boot();
    await flush();
    const list = rows();
    expect(list[0].querySelector(".workspace-switcher-stopped")).toBeFalsy();
    const marker = list[1].querySelector(".workspace-switcher-stopped");
    expect(marker).toBeTruthy();
    expect(marker.textContent).toBe("stopped");
  });

  it("navigates the tab to the peer's URL when a row is selected", async () => {
    setup();
    await boot();
    await flush();
    const assigned = ctx.window.location.assigned;
    expect(assigned).toHaveLength(0);
    rows()[1].click(); // gamma, port 8003
    // The peer listens on its own host (this server's bound host), not
    // the control plane's; the navigation base is status.host.
    expect(assigned).toEqual(["http://127.0.0.1:8003/"]);
  });

  it("opens the peers stream and replaces the rows on peers_updated", async () => {
    setup();
    await boot();
    await flush();
    // The stream hangs off the control-plane entry URL's /events path.
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toBe(CP_URL + "/events");
    sources[0].fire("peers_updated", { peers: [
      { id: "peer-d", name: "delta", port: 8004, running: true },
      { id: "peer-b", name: "beta", port: 8002, running: false },
    ] });
    // Full-snapshot semantics: the previous rows are gone wholesale.
    const list = rows();
    expect(list).toHaveLength(2);
    expect(list[0].querySelector(".workspace-switcher-name").textContent).toBe("delta");
    expect(list[1].querySelector(".workspace-switcher-stopped")).toBeTruthy();
  });

  it("leaves the rendered rows standing on a malformed stream frame", async () => {
    setup();
    await boot();
    await flush();
    const source = sources[0];
    const before = rows().length;
    source.listeners.peers_updated[0]({ data: "not json" });
    expect(rows()).toHaveLength(before);
    expect(rows()[0].querySelector(".workspace-switcher-name").textContent).toBe("beta");
  });

  it("leaves the header static when the status fetch fails", async () => {
    setup();
    fetchMock = installFetch([]); // every route 404s -> api.status throws
    await ctx.createWorkspaceSwitcherModule({ api: ctx.api }).boot();
    await flush();
    expect(triggerButton()).toBeFalsy();
    expect(flyout()).toBeFalsy();
    expect(sources).toHaveLength(0);
  });
});

run();