"use strict";

// // Tests for the Health screen's navigation surface: the side-menu
// button (positioned underneath Events), the nav-registry entry and
// its lifecycle contract, and the click-through to the view.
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

describe("Health screen: nav", () => {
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

  // -- nav ------------------------------------------------------------------

  // -- nav ------------------------------------------------------------------

  it("the side menu has a Health button after the Events and Prompts buttons", () => {
    setup();
    const buttons = dom.querySelectorAll("nav.side-nav button");
    const views = buttons.map((b) => b.dataset.view);
    expect(views).toContain("health");
    expect(views.indexOf("health")).toBe(views.indexOf("prompts") + 1);
    expect(views.indexOf("prompts")).toBe(views.indexOf("events") + 1);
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
});

run();
