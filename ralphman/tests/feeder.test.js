"use strict";

const { describe, it, expect, afterEach, buildDom, installFetch, run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

describe("Feeder panel", () => {
  let ctx, dom, fetchMock, feeder;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || []);
    const el = {
      feederStatus: dom.getElementById("feeder-status"),
      logOutput: dom.getElementById("log-output"),
    };
    feeder = ctx.createFeederModule({ api: ctx.api, el });
    feeder.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("shows running status with the running class", async () => {
    setup([{ method: "GET", url: "/api/feeder/status", body: { running: true } }]);
    await feeder.refreshStatus();
    expect(dom.getElementById("feeder-status").text()).toBe("Feeder running");
    expect(dom.getElementById("feeder-status").hasClass("running")).toBeTruthy();
    expect(dom.getElementById("feeder-status").dataset.status).toBe("running");
  });

  it("shows stopped status with the stopped class", async () => {
    setup([{ method: "GET", url: "/api/feeder/status", body: { running: false } }]);
    await feeder.refreshStatus();
    expect(dom.getElementById("feeder-status").text()).toBe("Feeder stopped");
    expect(dom.getElementById("feeder-status").hasClass("stopped")).toBeTruthy();
    expect(dom.getElementById("feeder-status").dataset.status).toBe("stopped");
  });

  it("exposes the status element as an ARIA live region", () => {
    setup();
    const status = dom.getElementById("feeder-status");
    expect(status.getAttribute("role")).toBe("status");
    expect(status.getAttribute("aria-live")).toBe("polite");
    expect(status.dataset.status).toBe("stopped");
  });

  it("starts the feeder from the start button and logs the message", async () => {
    setup([
      { method: "POST", url: "/api/feeder/start",
        body: { ok: true, message: "Feeder started (pid 42)." } },
      { method: "GET", url: "/api/feeder/status", body: { running: true } },
    ]);
    dom.getElementById("btn-start").click();
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
    expect(dom.getElementById("log-output").text()).toContain("Feeder started (pid 42).");
    expect(dom.getElementById("feeder-status").text()).toBe("Feeder running");
  });

  it("stops the feeder from the stop button", async () => {
    setup([
      { method: "DELETE", url: "/api/feeder/stop",
        body: { ok: true, message: "Feeder stopped." } },
      { method: "GET", url: "/api/feeder/status", body: { running: false } },
    ]);
    dom.getElementById("btn-stop").click();
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
    expect(dom.getElementById("log-output").text()).toContain("Feeder stopped.");
  });

  it("appends only new log text on successive polls", async () => {
    let poll = 0;
    setup([{
      method: "GET", url: /^\/api\/feeder\/log/,
      body: () => {
        poll++;
        return poll === 1
          ? { offset: 10, eof: 10, text: "first line\n" }
          : { offset: 21, eof: 21, text: "second line\n" };
      },
    }]);
    await feeder.pollLog();
    await feeder.pollLog();
    expect(dom.getElementById("log-output").text()).toBe("first line\nsecond line\n");
  });

  it("keeps the log tail pinned to the bottom while at the bottom", async () => {
    setup();
    const log = dom.getElementById("log-output");
    // Simulate a scrollable log: content taller than the viewport,
    // pinned to the bottom.
    log.clientHeight = 100;
    log.scrollHeight = 300;
    log.scrollTop = 200;
    feeder.appendLog("new line\n");
    // The view followed the new content to the bottom.
    expect(log.scrollTop).toBe(log.scrollHeight);
  });

  it("does not move the log scroll position when the user scrolled up", async () => {
    setup();
    const log = dom.getElementById("log-output");
    // The user scrolled up to read history: far from the bottom.
    log.clientHeight = 100;
    log.scrollHeight = 300;
    log.scrollTop = 50;
    feeder.appendLog("new line\n");
    // The line is appended, but the scroll position is untouched.
    expect(log.text()).toContain("new line");
    expect(log.scrollTop).toBe(50);
  });

  it("clears the log output and resets the offset", async () => {
    setup([{ method: "GET", url: /^\/api\/feeder\/log/,
             body: { offset: 5, eof: 5, text: "data" } }]);
    await feeder.pollLog();
    dom.getElementById("btn-clear-log").click();
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
    expect(dom.getElementById("log-output").text()).toBe("");
    expect(feeder.state.logOffset).toBe(0);
  });
});

run();
