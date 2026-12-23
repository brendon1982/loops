"use strict";

// Tests for the Prompts screen's navigation: the side-menu button
// placement and the view-registry registration. Same pattern as
// events-view-nav.test.js; shared boot/fixtures live in
// prompts-view-test-helpers.js.

const { describe, it, expect, run } = require("./harness.js");
const { setup, kindRows } = require("./prompts-view-test-helpers.js");

describe("Prompts screen: navigation", () => {
  let dom, ctx;

  it("the side menu has a Prompts button between Events and Health", () => {
    const h = setup();
    dom = h.dom; ctx = h.ctx;
    const views = [...dom.querySelectorAll("nav.side-nav button")]
      .map((b) => b.dataset.view);
    expect(views).toContain("prompts");
    expect(views.indexOf("prompts")).toBe(views.indexOf("events") + 1);
    expect(views.indexOf("health")).toBe(views.indexOf("prompts") + 1);
  });

  it("the view registry includes the prompts view with its container id", () => {
    const h = setup();
    const entry = h.ctx.getViewRegistry()
      .find((e) => e.name === "prompts");
    expect(entry).toBeTruthy();
    expect(entry.meta.viewId).toBe("prompts-view");
    // Load-once + manual Refresh: no intervals, no SSE; the boot
    // refresh and onShow both route through the module.
    expect(typeof entry.meta.refresh).toBe("function");
    expect(entry.meta.intervals).toBeUndefined();
    expect(typeof entry.meta.onShow).toBe("function");
  });

  it("the refresh button carries an aria-label and a painted icon", () => {
    const h = setup();
    const button = h.dom.getElementById("btn-refresh-prompts");
    expect(button.getAttribute("aria-label")).toBeTruthy();
    expect(button.getAttribute("title")).toBeTruthy();
    // The icon is painted via innerHTML (never a direct h() child).
    expect(button.querySelector(".icon")).toBeTruthy();
  });

  it("onShow loads the catalog once; the boot refresh does not refetch", async () => {
    const h = setup();
    await h.settle();
    const catalogCalls = h.fetchCalls.calls
      .filter((c) => c.url === "/api/prompts");
    expect(catalogCalls).toHaveLength(1);
    // The registry's boot refresh is the same guarded load-once call.
    const entry = h.ctx.getViewRegistry().find((e) => e.name === "prompts");
    entry.meta.refresh(h.mod);
    await h.settle();
    expect(h.fetchCalls.calls
      .filter((c) => c.url === "/api/prompts")).toHaveLength(1);
    expect(kindRows()).toHaveLength(4);
  });
});

run();
