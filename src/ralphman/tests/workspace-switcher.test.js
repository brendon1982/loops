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

  function reset() {
    ctx.window.location.assigned.length = 0;
  }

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

  // The peer rows only (index 0 = first peer): the control-plane row
  // also carries .workspace-switcher-row, so it is excluded here.
  function peerRows() {
    return rows().slice(1);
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
    // The title stays untouched: no trigger wiring, no modifier class.
    const title = dom.getElementById("app-title");
    expect(title.hasClass("workspace-switcher-title")).toBe(false);
    title.click();
    expect(flyout()).toBeFalsy();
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

  it("toggles a hidden flyout listing the control-plane row, the separator, and the peers", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    expect(panel).toBeTruthy();
    expect(panel.hasClass("popover")).toBe(true);
    expect(panel.hidden).toBe(true);
    triggerButton().click();
    expect(panel.hidden).toBe(false);
    // The control-plane row first, then the separator, then one row
    // per peer in payload order (each showing its name).
    const list = panel.querySelectorAll("li");
    expect(list).toHaveLength(4);
    expect(list[0].hasClass("workspace-switcher-row")).toBe(true);
    expect(list[0].querySelector(".workspace-switcher-name").textContent)
      .toBe("Back to control plane");
    expect(list[1].hasClass("workspace-switcher-separator")).toBe(true);
    expect(list[2].querySelector(".workspace-switcher-name").textContent).toBe("beta");
    expect(list[3].querySelector(".workspace-switcher-name").textContent).toBe("gamma");
    triggerButton().click();
    expect(panel.hidden).toBe(true);
  });

  // The switcher consumes the shared positioning helper
  // (popover-position.js): with fake measured rects (the
  // popover-position.test.js pattern — the shim itself reports no
  // geometry, so every other test exercises the CSS fallback path),
  // the panel gets inline offsets seating it 4px under the chevron
  // trigger, host-relative. Horizontal placement stays the
  // stylesheet's (side: "below").
  it("seats the flyout below the chevron trigger via the positioning helper", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    const trigger = triggerButton();
    const header = dom.querySelector("header");
    const win = ctx.window;
    const savedH = win.innerHeight;
    win.innerHeight = 700;
    // The chevron sits at viewport (180, 12) with a 16px box: bottom
    // edge 28. The header starts at the viewport origin.
    trigger.getBoundingClientRect =
      () => ({ left: 180, top: 12, width: 16, height: 16,
               right: 196, bottom: 28 });
    header.getBoundingClientRect =
      () => ({ left: 0, top: 0, width: 1200, height: 48,
               right: 1200, bottom: 48 });
    // The panel measures as a real 260x120 box at whatever offsets
    // it is seated at (the zero-width guard needs a measurable rect).
    panel.getBoundingClientRect = () => ({
      left: parseFloat(panel.style.left) || 0,
      top: parseFloat(panel.style.top) || 0,
      width: 260, height: 120,
      right: (parseFloat(panel.style.left) || 0) + 260,
      bottom: (parseFloat(panel.style.top) || 0) + 120,
    });
    try {
      // Opening seats the panel: below seat = trigger bottom 28
      // + gap 4 = 32 (host top 0); no flip (32 + 120 stays inside
      // the 700 viewport); "below" writes no left — the
      // stylesheet's seat column stands.
      trigger.click();
      expect(panel.hidden).toBe(false);
      expect(panel.style.top).toBe("32px");
      expect(panel.style.left).toBe(undefined);
    } finally {
      win.innerHeight = savedH;
    }
  });

  it("closes the flyout on an outside click", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    triggerButton().click();
    expect(panel.hidden).toBe(false);
    // A click anywhere outside the panel (here: the header itself,
    // the panel's sibling region) dismisses it.
    dom.querySelector("header").click();
    expect(panel.hidden).toBe(true);
  });

  it("keeps the flyout open on clicks inside the panel", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    triggerButton().click();
    expect(panel.hidden).toBe(false);
    // The control-plane row's click navigates the tab away (no
    // stopPropagation), but the panel is still open at that moment:
    // the click landed INSIDE the panel, so the outside-dismissal
    // listener must not close it.
    reset();
    rows()[0].click();
    expect(ctx.window.location.assigned).toHaveLength(1);
    expect(panel.hidden).toBe(false);
    // A running peer's row stops its bubble at the row level (the
    // row-flyout discipline): the panel stays open through it too.
    reset();
    rows()[1].click();
    expect(ctx.window.location.assigned).toHaveLength(1);
    expect(panel.hidden).toBe(false);
  });

  it("closes the flyout on Escape", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    triggerButton().click();
    expect(panel.hidden).toBe(false);
    dom.getElementById("app-title").keydown("Escape");
    expect(panel.hidden).toBe(true);
  });

  it("toggles the flyout from the title text as well as the chevron", async () => {
    setup();
    await boot();
    await flush();
    const panel = flyout();
    const title = dom.getElementById("app-title");
    // The title doubles as a trigger (pointer cursor via the modifier
    // class) once the flyout exists.
    expect(title.hasClass("workspace-switcher-title")).toBe(true);
    title.click();
    expect(panel.hidden).toBe(false);
    title.click();
    expect(panel.hidden).toBe(true);
  });

  it("navigates the tab to the control plane origin with its port on the control-plane row", async () => {
    setup();
    await boot();
    await flush();
    reset();
    rows()[0].click(); // the control-plane row
    // Unlike peer rows (which strip the port), the control-plane row
    // leads to the entry URL's origin WITH its port: the control
    // plane serves its UI shell there.
    expect(ctx.window.location.assigned).toEqual([CP_BASE + "/"]);
  });

  it("shows the stopped marker only for peers that are not running", async () => {
    setup();
    await boot();
    await flush();
    const list = rows();
    expect(list[1].querySelector(".workspace-switcher-stopped")).toBeFalsy();
    const marker = list[2].querySelector(".workspace-switcher-stopped");
    expect(marker).toBeTruthy();
    expect(marker.textContent).toBe("stopped");
  });

  it("navigates the tab to the peer's URL when a running row is selected", async () => {
    setup();
    await boot();
    await flush();
    reset();
    peerRows()[0].click(); // beta, port 8002
    // The peer listens on its own host (this server's bound host), not
    // the control plane's; the navigation base is status.host.
    expect(ctx.window.location.assigned).toEqual(["http://127.0.0.1:8002/"]);
  });

  it("disables a stopped peer row (aria-disabled) and does not navigate on click", async () => {
    setup();
    await boot();
    await flush();
    const stopped = rows()[2]; // gamma, not running
    expect(stopped.getAttribute("aria-disabled")).toBe("true");
    expect(stopped.hasClass("disabled")).toBe(true);
    reset();
    stopped.click();
    // The click is guarded: no navigation, and the stopped marker
    // stays visible on the disabled row.
    expect(ctx.window.location.assigned).toHaveLength(0);
    expect(stopped.querySelector(".workspace-switcher-stopped")).toBeTruthy();
    // A running peer's row carries no disabled state.
    const running = rows()[1]; // beta
    expect(running.getAttribute("aria-disabled")).toBe(null);
    expect(running.hasClass("disabled")).toBe(false);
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
    const list = peerRows();
    expect(list).toHaveLength(2);
    expect(list[0].querySelector(".workspace-switcher-name").textContent).toBe("delta");
    expect(list[1].querySelector(".workspace-switcher-stopped")).toBeTruthy();
  });

  it("re-renders a peer as disabled when a stream frame reports it stopped", async () => {
    setup();
    await boot();
    await flush();
    // beta starts running; a later frame reports the same peer stopped.
    sources[0].fire("peers_updated", { peers: [
      { id: "peer-b", name: "beta", port: 8002, running: true },
    ] });
    let row = peerRows()[0];
    expect(row.getAttribute("aria-disabled")).toBe(null);
    reset();
    row.click();
    expect(ctx.window.location.assigned).toEqual(["http://127.0.0.1:8002/"]);
    sources[0].fire("peers_updated", { peers: [
      { id: "peer-b", name: "beta", port: 8002, running: false },
    ] });
    row = peerRows()[0];
    expect(row.getAttribute("aria-disabled")).toBe("true");
    expect(row.hasClass("disabled")).toBe(true);
    expect(row.querySelector(".workspace-switcher-stopped")).toBeTruthy();
    reset();
    row.click();
    expect(ctx.window.location.assigned).toHaveLength(0);
  });

  it("leaves the rendered rows standing on a malformed stream frame", async () => {
    setup();
    await boot();
    await flush();
    const source = sources[0];
    const before = rows().length;
    source.listeners.peers_updated[0]({ data: "not json" });
    expect(rows()).toHaveLength(before);
    expect(peerRows()[0].querySelector(".workspace-switcher-name").textContent).toBe("beta");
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