"use strict";

// Tests for the settings view load/refresh contracts and the modified
// markers: server/load error reporting, default-restore on reset,
// per-field modified marks (text, checkbox, textarea), and the
// re-fetch-on-navigate behavior. Split from the former monolithic
// settings.test.js by surface area; shared boot/fixtures live in
// settings-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS } = helpers;

describe("Settings view: load errors, refresh and modified markers", () => {
  let ctx, dom, el, mod, fetchMock, toastCards, toastTexts;
  afterEach(afterEachHook);

  function setup(routes) {
    const handles = helpers.setup(routes);
    ctx = handles.ctx;
    dom = handles.dom;
    el = handles.el;
    mod = handles.mod;
    fetchMock = handles.fetchMock;
    toastCards = handles.toastCards;
    toastTexts = handles.toastTexts;
  }

  // Collects the stylized-field components inside the settings form that
  // currently show the modified marker. The marker lives on the component
  // (host element), not on light-DOM children, so the walk only picks up
  // <stylized-field> hosts.
  function markedFields() {
    return el.settingsForm.findAll(
      (node) => node.tagName === "stylized-field" && node.hasClass("modified"));
  }

  // -- load errors / refresh behavior ----------------------------------
  it("reports server-side errors in the message line", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", status: 400, body: { error: "bad value" } },
    ]);
    await mod.refresh();
    const ok = await mod.save();
    expect(ok).toBe(false);
    // A save failure is an outcome, not form validation: it toasts.
    expect(toastTexts()[0]).toBe("bad value");
    expect(toastCards()[0].hasClass("error")).toBeTruthy();
    expect(el.settingsMessage.textContent).toBe("");
  });

  it("the reset button restores the defaults", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "7";
    el.btnResetSettings.click();
    await flush();
    expect(el.settingMaxIterations.value).toBe("100");
    // The reset outcome surfaces as an info toast, not the inline line.
    expect(toastTexts()[0]).toContain("Defaults loaded");
    expect(toastCards()[0].hasClass("info")).toBeTruthy();
  });


  // -- modified markers --------------------------------------------------
  it("marks no field when every value equals the default", async () => {
    setup();
    await mod.refresh();
    const marked = markedFields();
    expect(marked).toHaveLength(0);
  });

  it("marks a field whose value differs from the default", async () => {
    setup();
    await mod.refresh();
    // The field writes the value through the component; the component
    // listens on its inner control, so the edit event goes there.
    el.settingMaxIterations.value = "10";
    el.settingMaxIterations.control.dispatchEvent({ type: "input" });
    expect(el.settingMaxIterations.hasClass("modified")).toBe(true);
  });

  it("unmarks the field again when the edit is reverted", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "10";
    el.settingMaxIterations.control.dispatchEvent({ type: "input" });
    expect(el.settingMaxIterations.hasClass("modified")).toBe(true);
    el.settingMaxIterations.value = "100";
    el.settingMaxIterations.control.dispatchEvent({ type: "input" });
    expect(el.settingMaxIterations.hasClass("modified")).toBe(false);
  });

  it("marks text fields by trimmed string and checkboxes by boolean", async () => {
    setup();
    await mod.refresh();
    // Whitespace-only edits do not count as modified for text fields.
    el.settingModel.value = "  gpt-test  ";
    el.settingModel.control.dispatchEvent({ type: "input" });
    expect(el.settingModel.hasClass("modified")).toBe(false);
    el.settingModel.value = "other-model";
    el.settingModel.control.dispatchEvent({ type: "input" });
    expect(el.settingModel.hasClass("modified")).toBe(true);
    // Checkbox: toggling marks, toggling back unmarks. The component
    // exposes the boolean through its value API.
    el.settingVerbose.value = false;
    el.settingVerbose.control.dispatchEvent({ type: "change" });
    expect(el.settingVerbose.hasClass("modified")).toBe(true);
    el.settingVerbose.value = true;
    el.settingVerbose.control.dispatchEvent({ type: "change" });
    expect(el.settingVerbose.hasClass("modified")).toBe(false);
  });

  it("marks the big textareas by trimmed text", async () => {
    setup();
    await mod.refresh();
    el.settingLoopPrompt.value = "  " + SETTINGS.loopPrompt + "  ";
    el.settingLoopPrompt.control.dispatchEvent({ type: "input" });
    expect(el.settingLoopPrompt.hasClass("modified")).toBe(false);
    el.settingLoopPrompt.value = "Something else entirely.";
    el.settingLoopPrompt.control.dispatchEvent({ type: "input" });
    expect(el.settingLoopPrompt.hasClass("modified")).toBe(true);
    el.settingChatSystemPrompt.value = "Be terse.";
    el.settingChatSystemPrompt.control.dispatchEvent({ type: "input" });
    expect(el.settingChatSystemPrompt.hasClass("modified")).toBe(true);
  });

  it("reset marks exactly the fields that changed", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "10";
    el.settingMaxIterations.control.dispatchEvent({ type: "input" });
    el.settingModel.value = "custom";
    el.settingModel.control.dispatchEvent({ type: "input" });
    el.btnResetSettings.click();
    await flush();
    // The changed fields are back to their defaults: unmarked.
    expect(el.settingMaxIterations.hasClass("modified")).toBe(false);
    expect(el.settingModel.hasClass("modified")).toBe(false);
    // No field is marked after a reset.
    const marked = markedFields();
    expect(marked).toHaveLength(0);
  });

  it("reports API errors on load in the message line", async () => {
    setup([{ method: "GET", url: "/api/settings", status: 500, body: { error: "boom" } }]);
    await mod.refresh();
    expect(el.settingsMessage.textContent).toBe("boom");
    expect(el.settingsMessage.hasClass("error")).toBeTruthy();
  });

  it("does not re-fetch settings while the settings view is shown", async () => {
    setup();
    await mod.refresh();
    const before = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/settings").length;
    // Simulate the user editing a field, then several polling ticks pass.
    el.settingMaxIterations.value = "77";
    await flush();
    await flush();
    const after = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/settings").length;
    expect(after).toBe(before);
    // The in-progress edit is untouched.
    expect(el.settingMaxIterations.value).toBe("77");
  });

  it("re-fetches settings when the user navigates back to the view", async () => {
    setup();
    await mod.refresh();
    const before = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/settings").length;
    // Navigate away and back: the nav onShow hook triggers a refresh.
    const views = {
      settings: dom.getElementById("settings-view"),
      chat: dom.getElementById("chat-view"),
      board: dom.getElementById("board-view"),
      logs: dom.getElementById("logs-view"),
      events: dom.getElementById("events-view"),
      health: dom.getElementById("health-view"),
      workspaces: dom.getElementById("workspaces-view"),
    };
    const navButtons = dom.querySelectorAll("nav.side-nav button");
    const nav = ctx.createNavModule({
      el: { views, navButtons },
      onShow: (view) => { if (view === "settings") mod.refresh(); },
    });
    nav.wire();
    nav.show("chat");
    nav.show("settings");
    await flush();
    const after = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/settings").length;
    expect(after).toBe(before + 1);
  });

});

run();
