"use strict";

// Tests for the Health screen: the nav button, the live data flow
// (attach on show / per-key close on leave / health_updated refetch /
// Refresh button fallback), the aggregate verdict, per-subsystem rows
// with their arbitrary data payload, the staleness flag, the
// empty-snapshot state, and the explicit no-polling contract.
//
// The module under test is static/js/health-view.js (registered as the
// "health" view). It consumes the read-only snapshot endpoint; the
// backend side is covered by the Python health tests.

const fs = require("fs");
const path = require("path");
const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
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

describe("Health screen", () => {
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

  // -- nav ------------------------------------------------------------------

  it("the side menu has a Health button underneath Events", () => {
    setup();
    const buttons = dom.querySelectorAll("nav.side-nav button");
    const views = buttons.map((b) => b.dataset.view);
    expect(views).toContain("health");
    expect(views.indexOf("health")).toBe(views.indexOf("events") + 1);
  });

  it("the nav registry includes the health view with its container id", () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "health");
    expect(entry).toBeTruthy();
    expect(entry.meta.viewId).toBe("health-view");
    // Live contract: the boot refresh is the same guarded load-once call
    // as onShow's (state.loaded makes it a no-op after the first fetch),
    // there are no intervals (the live signal replaces polling), and the
    // registration carries the subscribe-when-open lifecycle hooks.
    expect(typeof entry.meta.refresh).toBe("function");
    expect(entry.meta.intervals).toBeUndefined();
    expect(typeof entry.meta.onShow).toBe("function");
    expect(typeof entry.meta.onLeave).toBe("function");
  });

  it("clicking the Health button shows the health view", () => {
    setup();
    const nav = ctx.createNavModule({
      el: {
        views: Object.fromEntries(ctx.getViewRegistry()
          .map((entry) => [entry.name, dom.getElementById(entry.meta.viewId)])),
        navButtons: dom.querySelectorAll("nav.side-nav button"),
      },
    });
    nav.wire();
    const healthButton = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.dataset.view === "health");
    expect(healthButton).toBeTruthy();
    healthButton.click();
    expect(nav.active()).toBe("health");
    expect(dom.getElementById("health-view").hidden).toBeFalsy();
    expect(dom.getElementById("events-view").hidden).toBeTruthy();
  });

  // -- load-once + refresh ---------------------------------------------------

  it("refresh fetches the snapshot once and renders the rows", async () => {
    setup();
    await mod.refresh();
    expect(fetchCalls.calls.map((c) => c.url)).toContain("/api/health");
    expect(rows()).toHaveLength(2);
  });

  it("onShow loads once; a second show does not re-fetch", async () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "health");
    entry.meta.onShow(mod);
    await flush();
    expect(fetchCalls.calls).toHaveLength(1);
    entry.meta.onShow(mod);
    await flush();
    expect(fetchCalls.calls).toHaveLength(1);
  });

  // -- live SSE: subscribe-when-screen-open ----------------------------------

  // A setup variant with a fake EventSource and an optional body
  // function so a test can serve a different snapshot per fetch.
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
    return stream;
  }

  it("onShow attaches the health channel stream; a second show is a no-op", () => {
    setupLive();
    expect(sources).toHaveLength(0);
    const entry = ctx.getViewRegistry().find((e) => e.name === "health");
    entry.meta.onShow(mod);
    entry.meta.onShow(mod);
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toContain("channel=health");
  });

  it("onLeave closes the health channel stream per-key", () => {
    setupLive();
    const stream = ctx.createEventStream({ api: ctx.api });
    const mod2 = ctx.createHealthViewModule({ api: ctx.api, stream });
    const entry = ctx.getViewRegistry().find((e) => e.name === "health");
    entry.meta.onShow(mod2);
    const source = sources[0];
    // Leave drops the stream; a later show opens a fresh one.
    entry.meta.onLeave(mod2);
    expect(source.closed).toBeTruthy();
    expect(stream.state.streams.has("channel:health")).toBeFalsy();
  });

  it("a health_updated signal triggers a refetch and re-render", async () => {
    // The fixture body is a function: the first fetch serves the
    // original snapshot, later ones the degraded one — proving the
    // refetch re-rendered from fresh data, not a cache.
    let calls = 0;
    setupLive(() => {
      calls += 1;
      return calls === 1
        ? healthFixture()
        : healthFixture({ status: "degraded", generated_at: 5000 });
    });
    const entry = ctx.getViewRegistry().find((e) => e.name === "health");
    entry.meta.onShow(mod);
    await flush();
    expect(dom.getElementById("health-verdict").textContent).toContain("healthy");
    sources[0].fire("health_updated",
                    { subsystem: "watch-dispatcher", status: "degraded" });
    await flush();
    expect(fetchCalls.calls.filter((c) => c.url === "/api/health")).toHaveLength(2);
    expect(dom.getElementById("health-verdict").textContent).toContain("degraded");
  });

  it("the Refresh button still works while the stream is attached", async () => {
    // A single module + wire: wiring a second module onto the same DOM
    // button would double-count clicks and break the fetch assertion.
    const stream = setupLive();
    const entry = ctx.getViewRegistry().find((e) => e.name === "health");
    entry.meta.onShow(mod);
    await flush();
    expect(sources).toHaveLength(1);
    expect(stream.state.streams.has("channel:health")).toBeTruthy();
    const before = fetchCalls.calls.length;
    dom.getElementById("btn-refresh-health").click();
    await flush();
    // Exactly one additional fetch: the button stays a working manual
    // fallback alongside the live signal path.
    expect(fetchCalls.calls.length).toBe(before + 1);
    // The manual fallback never disturbs the attached stream.
    expect(sources[0].closed).toBeFalsy();
    expect(stream.state.streams.has("channel:health")).toBeTruthy();
  });

  it("the Refresh button re-fetches the snapshot", async () => {
    setup();
    await mod.refresh();
    expect(fetchCalls.calls).toHaveLength(1);
    dom.getElementById("btn-refresh-health").click();
    await flush();
    expect(fetchCalls.calls).toHaveLength(2);
    expect(rows()).toHaveLength(2);
  });

  it("a failed fetch shows the error in the list", async () => {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchCalls = installFetch([
      { method: "GET", url: "/api/health", status: 500,
        body: { error: "health exploded" } },
    ]);
    mod = ctx.createHealthViewModule({ api: ctx.api });
    mod.wire();
    await mod.refresh();
    expect(placeholder(dom.getElementById("health-list")).textContent)
      .toContain("health exploded");
  });

  it("a failed fetch renders an unknown verdict badge, not healthy", async () => {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchCalls = installFetch([
      { method: "GET", url: "/api/health", status: 500,
        body: { error: "health exploded" } },
    ]);
    mod = ctx.createHealthViewModule({ api: ctx.api });
    mod.wire();
    await mod.refresh();
    const verdict = dom.getElementById("health-verdict");
    const badge = verdict.children[0];
    // The error path must not masquerade as a healthy system: the badge
    // is the neutral "unknown" status, not "healthy".
    expect(badge.hasClass("status")).toBeTruthy();
    expect(badge.hasClass("unknown")).toBeTruthy();
    expect(badge.hasClass("healthy")).toBeFalsy();
    expect(badge.textContent).toBe("unknown");
  });

  it("a snapshot without a status renders an unknown verdict badge", async () => {
    setup({ generated_at: 5000, subsystems: {} });
    await mod.refresh();
    const badge = dom.getElementById("health-verdict").children[0];
    expect(badge.hasClass("unknown")).toBeTruthy();
    expect(badge.hasClass("healthy")).toBeFalsy();
  });

  // -- aggregate verdict ------------------------------------------------------

  it("the header order matches the card order: time-since, then verdict", async () => {
    setup();
    // The cards place the ago time before the status badge on the
    // heading row's right side; the header cluster must mirror that.
    const cluster = dom.getElementById("btn-refresh-health").parentNode;
    const ids = Array.from(cluster.children).map((c) => c.attributes.id);
    expect(ids).toEqual(["health-generated", "health-verdict", "btn-refresh-health"]);
  });

  it("renders the aggregate verdict at the top", async () => {
    setup(healthFixture({ status: "degraded" }));
    await mod.refresh();
    const verdict = dom.getElementById("health-verdict");
    expect(verdict.textContent).toContain("degraded");
    const badge = verdict.children[0];
    expect(badge.hasClass("status")).toBeTruthy();
    expect(badge.hasClass("degraded")).toBeTruthy();
  });

  it("the verdict badge color-codes every known status", async () => {
    for (const [status, cls] of [["healthy", "healthy"],
                                 ["degraded", "degraded"],
                                 ["wedged", "wedged"]]) {
      setup(healthFixture({ status }));
      await mod.refresh();
      const badge = dom.getElementById("health-verdict").children[0];
      expect(badge.hasClass(cls)).toBeTruthy();
    }
  });

  // -- subsystem rows ---------------------------------------------------------

  it("renders one row per subsystem with name and status", async () => {
    setup();
    await mod.refresh();
    const first = rows()[0];
    expect(first.textContent).toContain("watch-dispatcher");
    expect(first.textContent).toContain("healthy");
    expect(rows()[1].textContent).toContain("chat-consumer");
    expect(rows()[1].textContent).toContain("degraded");
  });

  it("the row status badge color-codes the status", async () => {
    setup();
    await mod.refresh();
    const badge = rows()[1].querySelectorAll(".health-status-badge")[0];
    expect(badge.hasClass("degraded")).toBeTruthy();
    const healthyBadge = rows()[0].querySelectorAll(".health-status-badge")[0];
    expect(healthyBadge.hasClass("healthy")).toBeTruthy();
  });

  it("renders the arbitrary data payload as a key/value list", async () => {
    setup();
    await mod.refresh();
    const row = rows()[0];
    const keys = row.querySelectorAll(".health-data-key").map((dt) => dt.textContent);
    expect(keys).toEqual(["queue_depth", "last_run"]);
    const values = row.querySelectorAll(".health-data-value").map((dd) => dd.textContent);
    expect(values).toEqual(["3", "ok"]);
  });

  it("lays each row out as heading, subheading, then data region", async () => {
    setup();
    await mod.refresh();
    const row = rows()[0];
    // The row is a vertical stack: the heading row first, then the
    // muted subheading, then the data region — not a single flex row
    // that collapses the payload into a narrow column.
    expect(row.children[0].hasClass("health-row-heading")).toBeTruthy();
    expect(row.children[1].hasClass("health-row-sub")).toBeTruthy();
    expect(row.children[2].hasClass("health-row-data")).toBeTruthy();
    expect(row.children).toHaveLength(3);
  });

  it("the heading row puts the name left and the badge + time right", async () => {
    setup();
    await mod.refresh();
    const heading = rows()[0].querySelectorAll(".health-row-heading")[0];
    // Exactly two regions: the name, then the right cluster.
    expect([...heading.children].map((c) => c.className))
      .toEqual(["health-row-name", "health-row-right"]);
    expect(heading.children[0].textContent).toBe("watch-dispatcher");
    // The right cluster holds the relative time first, then the status
    // badge (time closest to the name, badge at the far right).
    const right = heading.children[1];
    expect(right.hasClass("health-row-right")).toBeTruthy();
    expect([...right.children].map((c) => c.className))
      .toEqual(["health-row-published", "status health-status-badge healthy"]);
  });

  it("the subheading is muted and carries the secondary time context", async () => {
    setup();
    await mod.refresh();
    const sub = rows()[0].querySelectorAll(".health-row-sub")[0];
    expect(sub.hasClass("meta")).toBeTruthy();
    // The absolute clock time and the staleness threshold live here,
    // not on the heading row.
    expect(sub.querySelectorAll(".health-row-clock")).toHaveLength(1);
    expect(sub.querySelectorAll(".health-row-threshold")).toHaveLength(1);
    const heading = rows()[0].querySelectorAll(".health-row-heading")[0];
    expect(heading.querySelectorAll(".health-row-clock")).toHaveLength(0);
    expect(heading.querySelectorAll(".health-row-threshold")).toHaveLength(0);
  });

  it("a subsystem with no subheading context renders no subheading", async () => {
    setup(healthFixture({
      subsystems: {
        "legacy": { status: "healthy", published_at: null,
                    stale: false, effective_status: "healthy", data: {} },
      },
    }));
    await mod.refresh();
    const row = rows()[0];
    // No clock (never published) and no threshold: the subheading is
    // omitted entirely, leaving heading + data region.
    expect(row.querySelectorAll(".health-row-sub")).toHaveLength(0);
    expect(row.children[0].hasClass("health-row-heading")).toBeTruthy();
    expect(row.children[1].hasClass("health-row-data")).toBeTruthy();
    expect(row.children).toHaveLength(2);
  });

  it("groups each key/value pair into one row of the vertical stack", async () => {
    setup();
    await mod.refresh();
    const row = rows()[0];
    const pairs = row.querySelectorAll(".health-data-pair");
    expect(pairs).toHaveLength(2);
    // Each pair holds exactly its own key and value, in order.
    expect([...pairs[0].children].map((c) => c.textContent))
      .toEqual(["queue_depth", "3"]);
    expect([...pairs[1].children].map((c) => c.textContent))
      .toEqual(["last_run", "ok"]);
  });

  it("iterates whatever keys the endpoint returns (no hardcoded fields)", async () => {
    setup(healthFixture({
      subsystems: {
        "custom-thing": {
          status: "healthy",
          published_at: 4999,
          stale: false,
          effective_status: "healthy",
          data: { zebra: 1, apple: { nested: true }, empty: null },
        },
      },
    }));
    await mod.refresh();
    const row = rows()[0];
    const keys = row.querySelectorAll(".health-data-key").map((dt) => dt.textContent);
    expect(keys).toEqual(["zebra", "apple", "empty"]);
    const values = row.querySelectorAll(".health-data-value").map((dd) => dd.textContent);
    expect(values[0]).toBe("1");
    expect(values[1]).toContain('"nested":true');
  });

  it("shows the last publish time relative to now, prominently", async () => {
    setup();
    await mod.refresh();
    const published = rows()[0].querySelectorAll(".health-row-published")[0];
    // published_at 4997 vs the fixture's clock: the exact string depends
    // on the wall clock, so assert the shape instead.
    const ago = published.querySelectorAll(".health-row-ago")[0];
    expect(ago.textContent).toMatch(/^\d+[smhd] ago$|^never$/);
    // Prominence: the relative time is its own emphasized element, not
    // a muted footnote (the container no longer carries the muted class).
    expect(published.hasClass("meta")).toBeFalsy();
    expect(ago.hasClass("meta")).toBeFalsy();
    // It sits on the heading row's right side, with the status badge.
    const heading = rows()[0].querySelectorAll(".health-row-heading")[0];
    expect(heading.querySelectorAll(".health-row-published")).toHaveLength(1);
  });

  it("shows the absolute clock time alongside the relative time", async () => {
    setup();
    await mod.refresh();
    const clock = rows()[0].querySelectorAll(".health-row-clock")[0];
    expect(clock).toBeTruthy();
    expect(clock.textContent).toMatch(/^\d{2}:\d{2}:\d{2}$/);
  });

  it("shows the staleness threshold when the snapshot carries it", async () => {
    setup();
    await mod.refresh();
    const threshold = rows()[0].querySelectorAll(".health-row-threshold")[0];
    expect(threshold.textContent).toBe("threshold 120s");
  });

  it("omits the threshold context when the snapshot has none", async () => {
    setup(healthFixture({
      subsystems: {
        "legacy": { status: "healthy", published_at: 4999,
                    stale: false, effective_status: "healthy", data: {} },
      },
    }));
    await mod.refresh();
    expect(rows()[0].querySelectorAll(".health-row-threshold").length).toBe(0);
    expect(rows()[0].querySelectorAll(".health-row-clock").length).toBe(1);
  });

  it("a subsystem that never published renders a prominent 'never'", async () => {
    setup(healthFixture({
      subsystems: {
        "silent": { status: "healthy", published_at: null,
                    stale: false, effective_status: "healthy", data: {} },
      },
    }));
    await mod.refresh();
    const row = rows()[0];
    const ago = row.querySelectorAll(".health-row-ago")[0];
    expect(ago.textContent).toBe("never");
    // Prominent, not a tiny muted word: no muted class on the element.
    expect(ago.hasClass("meta")).toBeFalsy();
    // No absolute time to correlate with, and no threshold in the
    // fixture: the muted subheading is omitted entirely.
    expect(row.querySelectorAll(".health-row-clock").length).toBe(0);
    expect(row.querySelectorAll(".health-row-sub").length).toBe(0);
  });

  it("a stale subsystem is visually distinct even when healthy", async () => {
    setup(healthFixture({
      status: "wedged",
      subsystems: {
        "silent-publisher": {
          status: "healthy",
          published_at: 1000,
          stale_threshold: 120,
          stale: true,
          effective_status: "wedged",
          data: {},
        },
      },
    }));
    await mod.refresh();
    const row = rows()[0];
    expect(row.querySelectorAll(".health-row-stale").length).toBe(1);
    expect(row.textContent).toContain("(stale)");
    // The aggregator's effective status (wedged) drives the badge, not
    // the last reported one (healthy).
    const badge = row.querySelectorAll(".health-status-badge")[0];
    expect(badge.hasClass("wedged")).toBeTruthy();
    expect(badge.hasClass("healthy")).toBeFalsy();
  });

  // -- empty snapshot ---------------------------------------------------------

  it("an empty snapshot renders gracefully", async () => {
    setup(healthFixture({ status: "healthy", generated_at: null, subsystems: {} }));
    await mod.refresh();
    expect(rows()).toHaveLength(0);
    expect(placeholder(dom.getElementById("health-list")).textContent)
      .toContain("No subsystems reporting.");
    expect(dom.getElementById("health-verdict").textContent).toContain("healthy");
  });

  it("a subsystem without a data payload renders a no-data marker", async () => {
    setup(healthFixture({
      subsystems: { "bare": { status: "healthy", published_at: 4999,
                              stale: false, effective_status: "healthy" } },
    }));
    await mod.refresh();
    expect(rows()[0].textContent).toContain("no data");
  });

  // -- no subscriptions, no polling -------------------------------------------

  // -- layout contract (css/lists.css) ---------------------------------------

  it("the health row overrides the shared flex row with a vertical stack", () => {
    // The shared .item-list li rule lays rows out as a horizontal flex
    // row; without the override the summary and the data payload sit
    // side by side and the payload collapses into a narrow column.
    // The card chrome (background, border, radius) lives in the same
    // out-specifying rule.
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    // The override must out-specify .item-list li (0,1,1): a bare
    // .health-row (0,1,0) loses the cascade and the flex layout wins.
    // Anchor on the start of the line: the container-scoped sizing
    // rule (.health-container .item-list li.health-row) shares the
    // selector tail and must not be matched instead.
    const body = /^\.item-list li\.health-row\s*\{([^}]*)\}/m.exec(css);
    expect(body).toBeTruthy();
    expect(body[1]).toContain("display: block");
  });

  it("the card chrome rule out-specifies the shared flex row", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    // The chrome (background, border, radius) lives in the same
    // out-specifying rule as the display override.
    const body = /^\.item-list li\.health-row\s*\{([^}]*)\}/m.exec(css);
    expect(body).toBeTruthy();
    expect(body[1]).toContain("border-radius");
    expect(body[1]).toContain("border: 1px solid var(--border)");
    expect(body[1]).toContain("background: var(--panel)");
  });

  it("a stale row carries the stale accent class", async () => {
    setup(healthFixture({
      subsystems: { "wedged-one": { status: "healthy", published_at: 100,
                                    stale: true, stale_threshold: 120,
                                    effective_status: "healthy" } },
    }));
    await mod.refresh();
    const row = rows()[0];
    // The accent class marks the row for the warning-colored edge even
    // though its last reported status was healthy.
    expect(row.hasClass("health-row-stale")).toBeTruthy();
    expect(row.hasClass("health-row")).toBeTruthy();
  });

  it("a fresh row carries no stale accent class", async () => {
    setup();
    await mod.refresh();
    expect(rows()[0].hasClass("health-row-stale")).toBeFalsy();
  });

  it("a wedged-but-not-stale row carries the accent class", async () => {
    setup(healthFixture({
      subsystems: { "wedged-live": { status: "wedged", published_at: 4999,
                                     stale: false, stale_threshold: 120,
                                     effective_status: "wedged", data: {} } },
    }));
    await mod.refresh();
    // The effective status is wedged even though the heartbeat is
    // fresh: the accent edge still marks it for attention.
    expect(rows()[0].hasClass("health-row-stale")).toBeTruthy();
  });

  it("the stale accent is a warning-colored left edge", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.item-list li\.health-row\.health-row-stale\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    expect(body[1]).toContain("border-left: 3px solid var(--warn)");
  });

  it("the data pair is a horizontal row: fixed-width key, value fills the rest", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.health-data-pair\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // Horizontal baseline row, not a stacked column.
    expect(body[1]).toContain("align-items: baseline");
    expect(body[1]).not.toContain("flex-direction: column");
    // The key sits in a fixed-width column so every value starts at
    // the same x position.
    const key = /\.health-data-key\s*\{([^}]*)\}/.exec(css);
    expect(key).toBeTruthy();
    expect(key[1]).toContain("flex: 0 0 9rem");
  });

  it("the data payload is a single vertical stack of pairs", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.health-row-data\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // One pair per line, stacked vertically: no wrapping columns.
    expect(body[1]).toContain("display: flex");
    expect(body[1]).toContain("flex-direction: column");
  });

  it("the cards sit inside a darker container well", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.health-container\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // The container carries the darker page background so the lighter
    // card chrome reads as a distinct layer (the board-column idiom).
    expect(body[1]).toContain("background: var(--bg)");
    expect(body[1]).toContain("border-radius");
  });

  it("the cards wrap horizontally across the full width", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.health-container \.item-list\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // A wrapping flex row: cards sit side by side and wrap to new
    // rows when there is not enough horizontal space. No width cap:
    // the list uses the full container width, left-aligned.
    expect(body[1]).toContain("display: flex");
    expect(body[1]).toContain("flex-wrap: wrap");
    expect(body[1]).not.toContain("max-width");
    expect(body[1]).toContain("overflow-y: auto");
    const card = /\.health-container \.item-list li\.health-row\s*\{([^}]*)\}/.exec(css);
    expect(card).toBeTruthy();
    // Each card takes a share of the row within a min/max width band.
    expect(card[1]).toContain("flex: 1 1 18rem");
    expect(card[1]).toContain("max-width");
  });

  it("the container fills the panel height and the list scrolls", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.health-container\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // The chat-thread idiom: flex: 1 + min-height: 0 so the container
    // takes all the panel's remaining height.
    expect(body[1]).toContain("flex: 1");
    expect(body[1]).toContain("min-height: 0");
    expect(body[1]).toContain("display: flex");
    expect(body[1]).toContain("flex-direction: column");
  });

  it("the module source sets up no EventSource, interval or timeout", () => {
    const source = fs.readFileSync(path.join(STATIC_JS, "health-view.js"), "utf-8");
    // The view never owns a connection or a timer: the SSE stream comes
    // from the shared registry (deps.stream) and liveness comes from
    // health_updated signals, never from polling.
    expect(source).not.toMatch(/EventSource/);
    expect(source).not.toMatch(/setInterval/);
    expect(source).not.toMatch(/setTimeout/);
  });
});

run();