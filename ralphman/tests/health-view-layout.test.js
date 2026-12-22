"use strict";

// // Tests for the Health screen's layout contract against
// css/lists.css (vertical-stack rows, card chrome, the stale
// accent, the data-pair grid, the container well) and the
// explicit no-polling source contract (no EventSource, interval,
// or timeout owned by the module).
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

describe("Health screen: layout contract and no-polling", () => {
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

  // -- layout contract (css/lists.css) ---------------------------------------

  it("the health row overrides the shared flex row with a vertical stack", async () => {
    // The shared .item-list li rule lays rows out as a horizontal flex
    // row; the display flip to a vertical stack lives ONCE in the
    // shared .card-row helper (components.css) — the row builder adds
    // the class to every card row instead of each type repeating the
    // out-specifying override.
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "components.css"), "utf-8");
    const body = /^\.item-list li\.card-row\s*\{([^}]*)\}/m.exec(css);
    expect(body).toBeTruthy();
    expect(body[1]).toContain("display: block");
    // The builder puts the shared class on the rendered row.
    setup();
    await mod.refresh();
    expect(rows()[0].hasClass("card-row")).toBeTruthy();
    // A health card is not a click target: its buttons are, so the
    // row opts back to the default cursor.
    expect(rows()[0].hasClass("cursor-default")).toBeTruthy();
  });
  it("the card chrome rule out-specifies the shared flex row", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    // The chrome (background, border, radius) lives in the row type's
    // own rule; the display flip comes from the shared .card-row.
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
    // The left-edge accent is the shared .severity-left-warning
    // helper (lists.css severity section), painted by the row builder
    // via its class list — the per-type override is gone. The rules
    // sit after the row-chrome rules in lists.css (which loads after
    // components.css), so the card's border shorthand never repaints
    // the edge.
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /^\.item-list li\.severity-left-warning\s*\{([^}]*)\}/m.exec(css);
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
  it("the cards sit inside the shared darker container well", () => {
    // The well is the shared .container-well class (components.css),
    // the same one the events and workspaces screens use; the health
    // view's per-type .health-container rule is gone.
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "components.css"), "utf-8");
    const body = /\.container-well\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // The well carries the darker page background so the lighter
    // card chrome reads as a distinct layer (the board-column idiom).
    expect(body[1]).toContain("background: var(--bg)");
    expect(body[1]).toContain("border-radius");
    const partial = fs.readFileSync(
      path.join(STATIC_DIR, "partials", "view-health.html"), "utf-8");
    expect(partial).toContain("container-well");
    expect(partial).not.toContain("health-container");
  });
  it("the cards wrap horizontally across the full width", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "lists.css"), "utf-8");
    const body = /\.container-well \.item-list\s*\{([^}]*)\}/.exec(css);
    expect(body).toBeTruthy();
    // A wrapping flex row: cards sit side by side and wrap to new
    // rows when there is not enough horizontal space. No width cap:
    // the list uses the full container width, left-aligned.
    expect(body[1]).toContain("display: flex");
    expect(body[1]).toContain("flex-wrap: wrap");
    expect(body[1]).not.toContain("max-width");
    expect(body[1]).toContain("overflow-y: auto");
    const card = /\.container-well \.item-list li\.health-row\s*\{([^}]*)\}/.exec(css);
    expect(card).toBeTruthy();
    // Each card takes a share of the row within a min/max width band.
    expect(card[1]).toContain("flex: 1 1 18rem");
    expect(card[1]).toContain("max-width");
  });
  it("the container fills the panel height and the list scrolls", () => {
    const css = fs.readFileSync(path.join(STATIC_DIR, "css", "components.css"), "utf-8");
    const body = /\.container-well\s*\{([^}]*)\}/.exec(css);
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
