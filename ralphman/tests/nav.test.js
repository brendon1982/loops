"use strict";

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = fs.readFileSync(
  path.join(__dirname, "..", "static", "index.html"), "utf-8");

describe("Side navigation", () => {
  let ctx, dom, nav, shown;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    shown = [];
    const el = {
      views: {
        goals: dom.getElementById("goals-view"),
        feeder: dom.getElementById("feeder-view"),
        "current-loop": dom.getElementById("current-loop-view"),
        settings: dom.getElementById("settings-view"),
        chat: dom.getElementById("chat-view"),
        logs: dom.getElementById("logs-view"),
      },
      navButtons: dom.querySelectorAll("button"),
    };
    nav = ctx.createNavModule({
      el,
      onShow: (view, previous) => shown.push({ view, previous }),
    });
    nav.wire();
  }

  it("shows the goals view by default", () => {
    setup();
    nav.show("goals");
    expect(dom.getElementById("goals-view").hasClass("hidden")).toBeFalsy();
    expect(dom.getElementById("feeder-view").hasClass("hidden")).toBeTruthy();
    expect(dom.getElementById("logs-view").hasClass("hidden")).toBeTruthy();
  });

  it("switches to the feeder view when the feeder button is clicked", () => {
    setup();
    const feederButton = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "feeder");
    expect(feederButton).toBeTruthy();
    feederButton.click();
    expect(nav.active()).toBe("feeder");
    expect(dom.getElementById("feeder-view").hasClass("hidden")).toBeFalsy();
    expect(dom.getElementById("goals-view").hasClass("hidden")).toBeTruthy();
  });

  it("switches to the logs view and marks the logs button active", () => {
    setup();
    const logsButton = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "logs");
    logsButton.click();
    expect(nav.active()).toBe("logs");
    expect(logsButton.hasClass("active")).toBeTruthy();
    expect(dom.getElementById("logs-view").hasClass("hidden")).toBeFalsy();
  });

  it("falls back to the goals view for unknown views", () => {
    setup();
    nav.show("nonsense");
    expect(nav.active()).toBe("goals");
  });

  it("reports the shown view via the onShow callback", () => {
    setup();
    nav.show("settings");
    expect(shown.length).toBe(1);
    expect(shown[0].view).toBe("settings");
    expect(shown[0].previous).toBe(null);
    const logsButton = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "logs");
    logsButton.click();
    expect(shown.length).toBe(2);
    expect(shown[1].view).toBe("logs");
    expect(shown[1].previous).toBe("settings");
  });

  it("isActive() reflects the currently shown view", () => {
    setup();
    expect(nav.isActive("settings")).toBe(false);
    nav.show("settings");
    expect(nav.isActive("settings")).toBe(true);
    expect(nav.isActive("goals")).toBe(false);
  });

  it("show() updates location.hash to the view name", () => {
    setup();
    nav.show("chat");
    expect(ctx.location.hash).toBe("chat");
    nav.show("logs");
    expect(ctx.location.hash).toBe("logs");
  });

  it("show() sets data-active-view on the body", () => {
    setup();
    nav.show("feeder");
    expect(dom.body.getAttribute("data-active-view")).toBe("feeder");
    nav.show("goals");
    expect(dom.body.getAttribute("data-active-view")).toBe("goals");
  });

  it("show() marks exactly one nav button with aria-current", () => {
    setup();
    nav.show("chat");
    const marked = dom.querySelectorAll("button")
      .filter((b) => b.getAttribute("aria-current") === "page");
    expect(marked).toHaveLength(1);
    expect(marked[0].dataset.view).toBe("chat");
    // Moving to another view moves the marker.
    nav.show("logs");
    const markedAfter = dom.querySelectorAll("button")
      .filter((b) => b.getAttribute("aria-current") === "page");
    expect(markedAfter).toHaveLength(1);
    expect(markedAfter[0].dataset.view).toBe("logs");
  });

  it("initial load with a known hash selects the matching view", () => {
    setup();
    ctx.location.hash = "#chat";
    nav.show(nav.viewFromHash() || "goals");
    expect(nav.active()).toBe("chat");
    expect(dom.getElementById("chat-view").hasClass("hidden")).toBeFalsy();
    expect(dom.getElementById("goals-view").hasClass("hidden")).toBeTruthy();
    expect(ctx.location.hash).toBe("chat");
  });

  it("an unknown hash falls back to the goals view", () => {
    setup();
    ctx.location.hash = "#nonsense";
    nav.show(nav.viewFromHash() || "goals");
    expect(nav.active()).toBe("goals");
    expect(dom.getElementById("goals-view").hasClass("hidden")).toBeFalsy();
    expect(ctx.location.hash).toBe("goals");
  });
});

run();
