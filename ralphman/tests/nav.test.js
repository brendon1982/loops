"use strict";

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

describe("Side navigation", () => {
  let ctx, dom, nav, shown;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    shown = [];
    const el = {
      views: {
        settings: dom.getElementById("settings-view"),
        chat: dom.getElementById("chat-view"),
        board: dom.getElementById("board-view"),
        logs: dom.getElementById("logs-view"),
        events: dom.getElementById("events-view"),
        health: dom.getElementById("health-view"),
      },
      navButtons: dom.querySelectorAll("nav.side-nav button"),
    };
    nav = ctx.createNavModule({
      el,
      onShow: (view, previous) => shown.push({ view, previous }),
    });
    nav.wire();
  }

  it("shows the chat view by default", () => {
    setup();
    nav.show("chat");
    expect(dom.getElementById("chat-view").hidden).toBeFalsy();
    expect(dom.getElementById("settings-view").hidden).toBeTruthy();
    expect(dom.getElementById("logs-view").hidden).toBeTruthy();
  });

  it("switches to the logs view and marks the logs button active", () => {
    setup();
    const logsButton = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.dataset.view === "logs");
    logsButton.click();
    expect(nav.active()).toBe("logs");
    expect(logsButton.hasClass("active")).toBeTruthy();
    expect(dom.getElementById("logs-view").hidden).toBeFalsy();
  });

  it("falls back to the chat view for unknown views", () => {
    setup();
    nav.show("nonsense");
    expect(nav.active()).toBe("chat");
  });

  it("reports the shown view via the onShow callback", () => {
    setup();
    nav.show("settings");
    expect(shown.length).toBe(1);
    expect(shown[0].view).toBe("settings");
    expect(shown[0].previous).toBe(null);
    const logsButton = dom.querySelectorAll("nav.side-nav button")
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
    expect(nav.isActive("chat")).toBe(false);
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
    nav.show("settings");
    expect(dom.body.getAttribute("data-active-view")).toBe("settings");
    nav.show("chat");
    expect(dom.body.getAttribute("data-active-view")).toBe("chat");
  });

  it("show() marks exactly one nav button with aria-current", () => {
    setup();
    nav.show("chat");
    const marked = dom.querySelectorAll("nav.side-nav button")
      .filter((b) => b.getAttribute("aria-current") === "page");
    expect(marked).toHaveLength(1);
    expect(marked[0].dataset.view).toBe("chat");
    // Moving to another view moves the marker.
    nav.show("logs");
    const markedAfter = dom.querySelectorAll("nav.side-nav button")
      .filter((b) => b.getAttribute("aria-current") === "page");
    expect(markedAfter).toHaveLength(1);
    expect(markedAfter[0].dataset.view).toBe("logs");
  });

  it("initial load with a known hash selects the matching view", () => {
    setup();
    ctx.location.hash = "#logs";
    nav.show(nav.viewFromHash() || "chat");
    expect(nav.active()).toBe("logs");
    expect(dom.getElementById("logs-view").hidden).toBeFalsy();
    expect(dom.getElementById("chat-view").hidden).toBeTruthy();
    expect(ctx.location.hash).toBe("logs");
  });

  it("an unknown hash falls back to the chat view", () => {
    setup();
    ctx.location.hash = "#nonsense";
    nav.show(nav.viewFromHash() || "chat");
    expect(nav.active()).toBe("chat");
    expect(dom.getElementById("chat-view").hidden).toBeFalsy();
    expect(ctx.location.hash).toBe("chat");
  });

  it("the prototype button opens the prototype in a new tab without switching views", () => {
    setup();
    const prototypeButton = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.dataset.open === "prototype");
    expect(prototypeButton).toBeTruthy();
    ctx.window.opened = [];
    nav.show("logs");
    shown.length = 0;
    prototypeButton.click();
    expect(ctx.window.opened).toHaveLength(1);
    expect(ctx.window.opened[0].url).toBe("/prototype/index.html");
    expect(ctx.window.opened[0].target).toBe("_blank");
    // View switching and active-state machinery must not be touched.
    expect(nav.active()).toBe("logs");
    expect(shown).toHaveLength(0);
    expect(prototypeButton.hasClass("active")).toBeFalsy();
    expect(ctx.location.hash).toBe("logs");
  });
});

run();
