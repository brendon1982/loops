"use strict";

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = fs.readFileSync(
  path.join(__dirname, "..", "static", "index.html"), "utf-8");

describe("Side navigation", () => {
  let ctx, dom, nav;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    const el = {
      views: {
        goals: dom.getElementById("goals-view"),
        feeder: dom.getElementById("feeder-view"),
        "current-loop": dom.getElementById("current-loop-view"),
        settings: dom.getElementById("settings-view"),
        logs: dom.getElementById("logs-view"),
      },
      navButtons: dom.querySelectorAll("button"),
    };
    nav = ctx.createNavModule({ el });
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
});

run();
