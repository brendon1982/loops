"use strict";

// Tests for the log views' read_image "View image" module
// (static/js/log-image.js): the affordance predicate, the guarded
// route fetch (success -> body-mounted overlay; a non-2xx answer —
// the file was deleted after the event was recorded — toasts the
// server's message and never opens the overlay), and the overlay's
// close paths (backdrop click, Escape, URL release).

const { describe, it, expect, buildDom, beforeEach, afterEach,
        run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

describe("Log views: read_image View image module", () => {
  let dom, ctx, mod;

  // Boot a fake document with the client modules, stub globalThis.fetch
  // (the module's route fetch) and the URL object-URL pair (the blob
  // hand-off), so no real network or blob API is ever touched.
  // afterEach restores all three (every test file runs in its own
  // child process, but the module-level stubs must not leak between
  // the tests of this file either).
  let saved;
  beforeEach(() => { saved = null; });
  afterEach(() => {
    if (!saved) return;
    globalThis.fetch = saved.fetch;
  });
  // The vm context has no URL global of its own (the harness does not
  // provide one); the module reaches it through the context, so each
  // boot installs a recording stub there.
  function setup(fetchImpl) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    saved = { fetch: globalThis.fetch };
    globalThis.fetch = fetchImpl;
    ctx.URL = { createObjectURL: () => "blob:stub-image",
      revokeObjectURL: () => {} };
    mod = ctx.createLogImageModule();
  }

  // The overlay node currently mounted on the body (or null).
  function overlay() {
    return dom.body.find((c) => c.hasClass("log-image-viewer")) || null;
  }

  // Silence the module's deliberate logClientError reporting for one
  // error-path test (the best-effort contract logs by design; the
  // trace is expected, not a failure).
  function quiet(fn) {
    const original = console.error;
    console.error = () => {};
    return fn().finally(() => { console.error = original; });
  }

  it("logImageCallPath yields the path only for read_image with one", () => {
    setup();
    expect(mod.logImageCallPath({ name: "read_image",
      arguments: '{"path": "shots/a.png"}' })).toBe("shots/a.png");
    expect(mod.logImageCallPath({ name: "read_image",
      arguments: '{"path": ""}' })).toBeNull();
    expect(mod.logImageCallPath({ name: "run_command",
      arguments: '{"command": "ls"}' })).toBeNull();
    expect(mod.logImageCallPath(null)).toBeNull();
  });

  it("a successful fetch mounts the body overlay with the blob image", async () => {
    const routes = [];
    setup(async (url) => {
      routes.push(url);
      return { ok: true, status: 200, json: async () => ({}),
        blob: async () => ({ fake: "bytes" }) };
    });
    const result = await mod.viewLogImage({},
      { name: "read_image", arguments: '{"path": "shots/a.png"}' });
    expect(routes).toEqual([
      "/api/chat-image?path=" + encodeURIComponent("shots/a.png")]);
    const node = overlay();
    expect(node).toBeTruthy();
    expect(result).toBe(node);
    const img = node.children[0];
    expect(img.hasClass("log-image-viewer-img")).toBeTruthy();
    expect(img.src).toBe("blob:stub-image");
    expect(img.alt).toBe("a.png");
  });

  it("a non-2xx answer toasts the server message, no overlay", () =>
    quiet(async () => {
      setup(async () => ({ ok: false, status: 404,
        json: async () => ({ error: "image not found" }) }));
      const result = await mod.viewLogImage({},
        { name: "read_image", arguments: '{"path": "gone.png"}' });
      expect(result).toBeNull();
      expect(overlay()).toBeNull();
      const host = dom.querySelector("toast-host");
      const texts = Array.from(host.shadowRoot
        .querySelector(".toast-stack").children)
        .map((c) => c.querySelector(".toast-text").textContent);
      expect(texts).toContain("image not found");
    }));

  it("a non-JSON error body keeps the generic message", () =>
    quiet(async () => {
      setup(async () => ({ ok: false, status: 502,
        json: async () => { throw new Error("not json"); } }));
      await mod.viewLogImage({},
        { name: "read_image", arguments: '{"path": "a.png"}' });
      const host = dom.querySelector("toast-host");
      const texts = Array.from(host.shadowRoot
        .querySelector(".toast-stack").children)
        .map((c) => c.querySelector(".toast-text").textContent);
      expect(texts).toContain("File no longer available.");
      expect(overlay()).toBeNull();
    }));

  it("a network-level failure toasts the generic message", () =>
    quiet(async () => {
      setup(async () => { throw new Error("network down"); });
      const result = await mod.viewLogImage({},
        { name: "read_image", arguments: '{"path": "a.png"}' });
      expect(result).toBeNull();
      expect(overlay()).toBeNull();
      const host = dom.querySelector("toast-host");
      const texts = Array.from(host.shadowRoot
        .querySelector(".toast-stack").children)
        .map((c) => c.querySelector(".toast-text").textContent);
      expect(texts).toContain("File no longer available.");
    }));

  it("clicking the overlay closes it; Escape closes it too", async () => {
    setup(async () => ({ ok: true, status: 200,
      json: async () => ({}), blob: async () => ({}) }));
    await mod.viewLogImage({},
      { name: "read_image", arguments: '{"path": "a.png"}' });
    expect(overlay()).toBeTruthy();
    // A click anywhere (the backdrop included) closes it.
    overlay().click();
    expect(overlay()).toBeNull();
    await mod.viewLogImage({},
      { name: "read_image", arguments: '{"path": "b.png"}' });
    expect(overlay()).toBeTruthy();
    // Escape on the document closes it (the fake document's listener
    // registry is the seam the module installs into).
    for (const fn of (dom.listeners.keydown || []).slice()) {
      fn({ key: "Escape" });
    }
    expect(overlay()).toBeNull();
  });

  it("closeOverlay releases the object URL and unmounts", async () => {
    let revoked = 0;
    setup(async () => ({ ok: true, status: 200,
      json: async () => ({}), blob: async () => ({}) }));
    ctx.URL.revokeObjectURL = () => { revoked += 1; };
    await mod.viewLogImage({},
      { name: "read_image", arguments: '{"path": "a.png"}' });
    expect(overlay()).toBeTruthy();
    mod.closeOverlay();
    expect(overlay()).toBeNull();
    expect(revoked).toBe(1);
    // A second close is a no-op (the overlay is already gone).
    mod.closeOverlay();
    expect(revoked).toBe(1);
  });

  it("a call without a usable path fetches nothing", async () => {
    let calls = 0;
    setup(async () => { calls += 1; return { ok: true, status: 200,
      json: async () => ({}), blob: async () => ({}) }; });
    const result = await mod.viewLogImage({},
      { name: "read_file", arguments: '{"path": "a.py"}' });
    expect(result).toBeNull();
    expect(calls).toBe(0);
  });
});

run();