"use strict";

// // Tests for the Events screen's navigation: the side-menu
// button placement and the view-registry registration.
//
// Split from the former monolithic events-view.test.js by surface area;
// shared boot/fixtures live in events-view-test-helpers.js. Every test
// moved verbatim.

const fs = require("fs");
const path = require("path");
const { describe, it, expect, flush, run, buildDom, installFetch } = require("./harness.js");
const { loadClientModules, STATIC_JS } = require("./load.js");
const helpers = require("./events-view-test-helpers.js");
const { setup: _setup, setupLive: _setupLive, queueRows, deadLetterRows,
  placeholder, scrollList,  } = helpers;

describe("Events screen: navigation", () => {
  // Per-boot handles; the local setup()/setupLive() wrappers capture
  // them so the test bodies keep the exact names from the monolith.
  let dom, ctx, mod, fetchCalls, sources;

  function setup(routes) {
    const h = _setup(routes);
    dom = h.dom; ctx = h.ctx; mod = h.mod;
    fetchCalls = h.fetchCalls; sources = h.sources;
  }

  function setupLive(routes) {
    const h = _setupLive(routes);
    dom = h.dom; ctx = h.ctx; mod = h.mod;
    fetchCalls = h.fetchCalls; sources = h.sources;
    return h.stream;
  }

  // -- nav ------------------------------------------------------------------

  it("the side menu has an Events button underneath Logs", () => {
    setup();
    const buttons = dom.querySelectorAll("nav.side-nav button");
    const views = buttons.map((b) => b.dataset.view);
    expect(views).toContain("events");
    expect(views.indexOf("events")).toBe(views.indexOf("logs") + 1);
  });

  it("the nav registry includes the events view with its container id", () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "events");
    expect(entry).toBeTruthy();
    expect(entry.meta.viewId).toBe("events-view");
    // Live contract: the boot refresh is the same guarded load-once
    // call as onShow's (state.loaded makes it a no-op after the first
    // fetch), there are no intervals (the live signal replaces polling),
    // and the registration carries the subscribe-when-open lifecycle
    // hooks.
    expect(typeof entry.meta.refresh).toBe("function");
    expect(entry.meta.intervals).toBeUndefined();
    expect(typeof entry.meta.onShow).toBe("function");
    expect(typeof entry.meta.onLeave).toBe("function");
  });

  it("clicking the Events button shows the events view", () => {
    setup();
    // Wire the real nav over the assembled page (the registry supplies
    // the view list, so the events view is navigable without a nav.js
    // change).
    const nav = ctx.createNavModule({
      el: {
        views: Object.fromEntries(ctx.getViewRegistry()
          .map((entry) => [entry.name, dom.getElementById(entry.meta.viewId)])),
        navButtons: dom.querySelectorAll("nav.side-nav button"),
      },
    });
    nav.wire();
    const eventsButton = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.dataset.view === "events");
    expect(eventsButton).toBeTruthy();
    eventsButton.click();
    expect(nav.active()).toBe("events");
    expect(dom.getElementById("events-view").hidden).toBeFalsy();
    expect(dom.getElementById("logs-view").hidden).toBeTruthy();
  });
});

run();
