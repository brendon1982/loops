"use strict";

// Tests for the live config apply on a successful settings save: the
// saving tab refetches GET /api/settings and runs the same apply seam
// the page-injection script uses (setAppConfig), so client-facing
// config changes take effect without a reload; a failed refetch is
// best-effort and leaves the config untouched. Split from
// settings-render.test.js by surface area; shared boot/fixtures live in
// settings-test-helpers.js.

const { describe, it, expect, afterEach, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS, SKILL_ENTRIES } = helpers;

describe("Settings view: live config apply on save", () => {
  let ctx, dom, el, mod, fetchMock;
  afterEach(afterEachHook);

  function setupRoutes(routes) {
    const handles = helpers.setup(routes);
    ctx = handles.ctx;
    dom = handles.dom;
    el = handles.el;
    mod = handles.mod;
    fetchMock = handles.fetchMock;
  }

  it("a successful save refetches the settings and applies the config", async () => {
    // The GET route always returns dateFormat "iso": the initial
    // refresh leaves the config unset (default ""), and the post-save
    // refetch must install "iso" through the same setter seam the page
    // injection calls.
    setupRoutes([
      { method: "GET", url: "/api/settings",
        body: { settings: Object.assign({}, SETTINGS,
          { dateFormat: "iso" }), defaults: SETTINGS } },
      { method: "GET", url: "/api/skills", body: { skills: SKILL_ENTRIES } },
      { method: "POST", url: "/api/settings",
        body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    expect(ctx.getDateFormat()).toBe("");
    el.settingDateFormat.value = "iso";
    const ok = await mod.save();
    expect(ok).toBe(true);
    // The refetch happened: a GET /api/settings after the POST.
    const getCalls = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/settings");
    expect(getCalls.length >= 2).toBe(true);
    // The config applied live in the saving tab.
    expect(ctx.getDateFormat()).toBe("iso");
  });

  it("a failed refetch leaves the applied config untouched", async () => {
    // The POST flips the flag that makes the next GET throw, so the
    // post-save refetch fails; the config must keep its previous value
    // and the save must still report success. Seed the config first
    // (as the page injection would) so "untouched" is observable.
    let saved = false;
    setupRoutes([
      { method: "GET", url: "/api/settings",
        body: () => {
          if (saved) throw new Error("refetch boom");
          return { settings: SETTINGS, defaults: SETTINGS };
        } },
      { method: "GET", url: "/api/skills", body: { skills: SKILL_ENTRIES } },
      { method: "POST", url: "/api/settings",
        body: () => { saved = true; return { ok: true, settings: SETTINGS }; } },
    ]);
    await mod.refresh();
    ctx.setAppConfig(ctx.appConfigFromSettings({ dateFormat: "iso" }));
    expect(ctx.getDateFormat()).toBe("iso");
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(ctx.getDateFormat()).toBe("iso");
  });

});

run();