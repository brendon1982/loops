"use strict";

// // Tests for the Health screen's data flow: the load-once +
// Refresh-button behavior, the live SSE channel (subscribe on
// show, per-key close on leave, health_updated refetch, the
// working manual fallback), and the failed-fetch paths.
//
// Split from the former monolithic health-view.test.js by surface
// area; shared boot/fixtures live in health-view-test-helpers.js.
// Every test moved verbatim.

const fs = require("fs");
const path = require("path");
const { describe, it, expect, flush, run, buildDom, installFetch } = require("./harness.js");
const { loadClientModules, STATIC_JS, STATIC_DIR } = require("./load.js");
const helpers = require("./health-view-test-helpers.js");
const { setup: _setup, setupLive: _setupLive, rows, placeholder,
  healthFixture, INDEX_HTML } = helpers;

describe("Health screen: live data flow", () => {
  // Per-boot handles; the local setup()/setupLive() wrappers capture
  // them so the test bodies keep the exact names from the monolith.
  let dom, ctx, mod, fetchCalls, sources;

  function setup(body) {
    const h = _setup(body);
    dom = h.dom; ctx = h.ctx; mod = h.mod;
    fetchCalls = h.fetchCalls; sources = h.sources;
  }

  function setupLive(body) {
    const h = _setupLive(body);
    dom = h.dom; ctx = h.ctx; mod = h.mod;
    fetchCalls = h.fetchCalls; sources = h.sources;
    return h.stream;
  }

  // -- load-once + refresh ---------------------------------------------------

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
});

run();
