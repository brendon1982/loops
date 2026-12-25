"use strict";

// Tests for the workspace-name header swap (static/js/workspace-name.js):
// when /api/status reports a control-plane URL, the header's h1 shows
// the registry entry's name; every failure path (no URL, fetch failure,
// non-200, missing name) leaves the static "RalphMan" heading untouched.
//
// The server side (/api/status carrying control_plane, the control
// plane's registry-entry GET with CORS) is covered by the Python tests;
// here only the client wiring is exercised.

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

const CP_URL = "http://127.0.0.1:8100/api/workspaces/entry-abc";

// A status payload in the /api/status shape (server-side: ralphman/status_api.py).
function status(overrides) {
  return Object.assign({
    workspace_directory: "C:\\ws\\alpha",
    data_directory: "C:\\ws\\alpha-data",
    instance: "alpha",
    host: "127.0.0.1",
    port: 8001,
    control_plane: CP_URL,
  }, overrides);
}

describe("workspace name", () => {
  let dom, ctx, fetchMock;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("swaps the heading for the registry entry name when a control plane is set", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
      { method: "GET", url: CP_URL, body: { id: "entry-abc", name: "alpha workspace" } },
    ]);
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("app-title").textContent).toBe("alpha workspace");
  });

  it("leaves the heading untouched when control_plane is null", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status({ control_plane: null }) },
    ]);
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("app-title").textContent).toBe("RalphMan");
  });

  it("leaves the heading untouched when the control-plane fetch fails", async () => {
    setup();
    // The control-plane URL has no route -> 404 (ok: false).
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
    ]);
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("app-title").textContent).toBe("RalphMan");
  });

  it("leaves the heading untouched on a non-200 control-plane response", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
      { method: "GET", url: CP_URL, status: 410, body: { error: "gone" } },
    ]);
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("app-title").textContent).toBe("RalphMan");
  });

  it("leaves the heading untouched when the entry carries no name", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
      { method: "GET", url: CP_URL, body: { id: "entry-abc" } },
    ]);
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("app-title").textContent).toBe("RalphMan");
  });

  it("leaves the heading untouched when the status fetch fails", async () => {
    setup();
    fetchMock = installFetch([]); // every route 404s -> api.status throws
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    expect(dom.getElementById("app-title").textContent).toBe("RalphMan");
  });

  it("does not disturb the instance indicator", async () => {
    setup();
    fetchMock = installFetch([
      { method: "GET", url: "/api/status", body: status() },
      { method: "GET", url: CP_URL, body: { id: "entry-abc", name: "alpha workspace" } },
    ]);
    await ctx.createInstanceIndicatorModule({ api: ctx.api }).refresh();
    await ctx.createWorkspaceNameModule({ api: ctx.api }).refresh();
    await flush();
    const indicator = dom.getElementById("instance-indicator");
    expect(indicator.hidden).toBeFalsy();
    expect(indicator.textContent).toBe("alpha — C:\\ws\\alpha");
    expect(dom.getElementById("app-title").textContent).toBe("alpha workspace");
  });
});

run();