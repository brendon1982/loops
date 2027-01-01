"use strict";

// // Tests for the Health screen's rendered content: the aggregate
// verdict badge and header order, one row per subsystem with its
// status badge and arbitrary data payload, the heading/subheading
// layout, relative and absolute publish times, the staleness
// threshold, the never-published and stale states, and the
// empty-snapshot state.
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

describe("Health screen: verdict and subsystem rows", () => {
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

  // -- aggregate verdict ------------------------------------------------------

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
});

run();
