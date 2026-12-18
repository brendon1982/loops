"use strict";

// Tests for the instance identity indicator (static/js/instance-indicator.js):
// the header element names the workspace directory (and instance, when
// set) fetched from the status endpoint, and a failed fetch leaves the
// indicator hidden.
//
// The backend side (/api/status) is covered by the Python status tests;
// here only the client wiring and formatting are exercised.

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

// A status payload in the /api/status shape (server-side: ralphman/status_api.py).
const STATUS = {
  workspace_directory: "C:\\ws\\alpha",
  data_directory: "C:\\ws\\alpha-data",
  instance: "alpha",
  host: "127.0.0.1",
  port: 8001,
};

describe("instance indicator", () => {
  let dom, ctx, fetchMock;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("fills the header indicator with the workspace directory and instance", async () => {
    setup();
    fetchMock = installFetch([{ method: "GET", url: "/api/status", body: STATUS }]);
    await ctx.createInstanceIndicatorModule({ api: ctx.api }).refresh();
    await flush();
    const el = dom.getElementById("instance-indicator");
    expect(el.hidden).toBeFalsy();
    expect(el.textContent).toBe("alpha — C:\\ws\\alpha");
  });

  it("tooltip carries both directories and the bound port", async () => {
    setup();
    fetchMock = installFetch([{ method: "GET", url: "/api/status", body: STATUS }]);
    await ctx.createInstanceIndicatorModule({ api: ctx.api }).refresh();
    await flush();
    const el = dom.getElementById("instance-indicator");
    expect(el.title).toContain("C:\\ws\\alpha");
    expect(el.title).toContain("C:\\ws\\alpha-data");
    expect(el.title).toContain("127.0.0.1:8001");
  });

  it("omits the instance prefix for the default instance", async () => {
    setup();
    const status = Object.assign({}, STATUS, { instance: null });
    fetchMock = installFetch([{ method: "GET", url: "/api/status", body: status }]);
    await ctx.createInstanceIndicatorModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("instance-indicator").textContent)
      .toBe("C:\\ws\\alpha");
  });

  it("a failed status fetch leaves the indicator hidden", async () => {
    setup();
    fetchMock = installFetch([]); // every route 404s -> api.request throws
    await ctx.createInstanceIndicatorModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("instance-indicator").hidden).toBeTruthy();
  });
});

run();
