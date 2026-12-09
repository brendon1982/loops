"use strict";

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

const SETTINGS = {
  model: "gpt-test",
  baseUrl: "http://127.0.0.1:8080/v1",
  maxIterations: 100,
  maxSteps: 250,
  progressSteps: 5,
  commandTimeout: 120,
  maxOutput: 102400,
  maxTokens: 16384,
  pollInterval: 0.25,
  killGraceTimeout: 5,
  taskkillTimeout: 10,
  maxWriteSize: 1000000,
  maxEditHunks: 50,
  boardQueryLimit: 100,
  boardSearchLimit: 20,
  interval: 1,
  verbose: true,
  chatSystemPrompt: "You are a helpful assistant.",
  chatDuplicateStopAt: 8,
  loopPrompt: "You are Ralph, an autonomous coding agent.",
};

describe("Settings view", () => {
  let ctx, dom, el, mod, fetchMock;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    el = {
      settingsForm: dom.getElementById("settings-form"),
      settingModel: dom.getElementById("setting-model"),
      settingBaseUrl: dom.getElementById("setting-base-url"),
      settingMaxIterations: dom.getElementById("setting-max-iterations"),
      settingMaxSteps: dom.getElementById("setting-max-steps"),
      settingProgressSteps: dom.getElementById("setting-progress-steps"),
      settingCommandTimeout: dom.getElementById("setting-command-timeout"),
      settingMaxOutput: dom.getElementById("setting-max-output"),
      settingMaxTokens: dom.getElementById("setting-max-tokens"),
      settingPollInterval: dom.getElementById("setting-poll-interval"),
      settingKillGraceTimeout: dom.getElementById("setting-kill-grace-timeout"),
      settingTaskkillTimeout: dom.getElementById("setting-taskkill-timeout"),
      settingMaxWriteSize: dom.getElementById("setting-max-write-size"),
      settingMaxEditHunks: dom.getElementById("setting-max-edit-hunks"),
      settingBoardQueryLimit: dom.getElementById("setting-board-query-limit"),
      settingBoardSearchLimit: dom.getElementById("setting-board-search-limit"),
      settingInterval: dom.getElementById("setting-interval"),
      settingVerbose: dom.getElementById("setting-verbose"),
      settingChatSystemPrompt: dom.getElementById("setting-chat-system-prompt"),
      settingChatDuplicateStopAt: dom.getElementById("setting-chat-duplicate-stop-at"),
      settingLoopPrompt: dom.getElementById("setting-loop-prompt"),
      settingsMessage: dom.getElementById("settings-message"),
      btnSaveSettings: dom.getElementById("btn-save-settings"),
      btnResetSettings: dom.getElementById("btn-reset-settings"),
    };
    fetchMock = installFetch(routes || [{
      method: "GET",
      url: "/api/settings",
      body: { settings: SETTINGS, defaults: SETTINGS },
    }, {
      method: "POST",
      url: "/api/settings",
      body: (url, options) => ({
        ok: true,
        settings: JSON.parse((options && options.body) || "{}"),
      }),
    }]);
    // The fake fetch only receives (url, options); capture the request
    // body via a wrapper so tests can inspect what was sent.
    const inner = globalThis.fetch;
    globalThis.fetch = async (url, options) => {
      if (options && options.body) {
        fetchMock.lastBody = JSON.parse(options.body);
      }
      return inner(url, options);
    };
    mod = ctx.createSettingsModule({ api: ctx.api, el });
    mod.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("has a side menu item called Settings", () => {
    setup();
    const button = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "settings");
    expect(button).toBeTruthy();
    expect(button.textContent.trim()).toBe("Settings");
  });

  it("populates the form fields from GET /api/settings", async () => {
    setup();
    await mod.refresh();
    expect(el.settingModel.value).toBe("gpt-test");
    expect(el.settingBaseUrl.value).toBe("http://127.0.0.1:8080/v1");
    expect(el.settingMaxIterations.value).toBe("100");
    expect(el.settingMaxSteps.value).toBe("250");
    expect(el.settingProgressSteps.value).toBe("5");
    expect(el.settingCommandTimeout.value).toBe("120");
    expect(el.settingMaxOutput.value).toBe("102400");
    expect(el.settingMaxTokens.value).toBe("16384");
    expect(el.settingPollInterval.value).toBe("0.25");
    expect(el.settingKillGraceTimeout.value).toBe("5");
    expect(el.settingTaskkillTimeout.value).toBe("10");
    expect(el.settingMaxWriteSize.value).toBe("1000000");
    expect(el.settingMaxEditHunks.value).toBe("50");
    expect(el.settingBoardQueryLimit.value).toBe("100");
    expect(el.settingBoardSearchLimit.value).toBe("20");
    expect(el.settingInterval.value).toBe("1");
    expect(el.settingVerbose.checked).toBe(true);
    expect(el.settingChatSystemPrompt.value).toBe("You are a helpful assistant.");
    expect(el.settingChatDuplicateStopAt.value).toBe("8");
    expect(el.settingLoopPrompt.value).toBe("You are Ralph, an autonomous coding agent.");
  });

  it("populates the chat system prompt field from the settings", async () => {
    const custom = Object.assign({}, SETTINGS,
      { chatSystemPrompt: "Answer like a pirate." });
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: custom, defaults: custom } },
    ]);
    await mod.refresh();
    expect(el.settingChatSystemPrompt.value).toBe("Answer like a pirate.");
  });

  it("populates the loop prompt field from the settings", async () => {
    const custom = Object.assign({}, SETTINGS,
      { loopPrompt: "Custom loop instructions." });
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: custom, defaults: custom } },
    ]);
    await mod.refresh();
    expect(el.settingLoopPrompt.value).toBe("Custom loop instructions.");
  });

  it("sends loopPrompt in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingLoopPrompt.value = "  Trim me.  ";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.loopPrompt).toBe("Trim me.");
  });

  it("rejects an empty loop prompt", async () => {
    setup();
    await mod.refresh();
    el.settingLoopPrompt.value = "   ";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Loop prompt");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("sends chatSystemPrompt in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingChatSystemPrompt.value = "  Be terse.  ";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.chatSystemPrompt).toBe("Be terse.");
  });

  it("the reset button restores the default chat system prompt", async () => {
    setup();
    await mod.refresh();
    el.settingChatSystemPrompt.value = "changed";
    el.btnResetSettings.click();
    await flush();
    expect(el.settingChatSystemPrompt.value).toBe("You are a helpful assistant.");
  });

  it("the save button issues a save request with the form values", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingMaxIterations.value = "42";
    el.btnSaveSettings.click();
    await flush();
    const saveCall = fetchMock.calls.find((c) => c.method === "POST"
      && c.url === "/api/settings");
    expect(saveCall).toBeTruthy();
    const payload = fetchMock.lastBody;
    expect(payload.maxIterations).toBe(42);
    expect(payload.baseUrl).toBe("http://127.0.0.1:8080/v1");
    expect(payload.verbose).toBe(true);
    expect(el.settingsMessage.textContent).toContain("Settings saved");
  });

  it("shows a client-side validation error without calling the API", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max iterations");
    expect(el.settingsMessage.hasClass("error")).toBeTruthy();
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects an invalid base URL", async () => {
    setup();
    await mod.refresh();
    el.settingBaseUrl.value = "not-a-url";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Base URL");
  });

  it("rejects progress steps below 1", async () => {
    setup();
    await mod.refresh();
    el.settingProgressSteps.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Progress steps");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("sends progressSteps in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingProgressSteps.value = "8";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.progressSteps).toBe(8);
  });

  it("rejects a chat duplicate stop threshold below 1", async () => {
    setup();
    await mod.refresh();
    el.settingChatDuplicateStopAt.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Chat duplicate stop threshold");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("sends chatDuplicateStopAt in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingChatDuplicateStopAt.value = "12";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.chatDuplicateStopAt).toBe(12);
  });

  it("rejects a max output below 500", async () => {
    setup();
    await mod.refresh();
    el.settingMaxOutput.value = "100";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max output");
  });

  it("rejects a max tokens below 1", async () => {
    setup();
    await mod.refresh();
    el.settingMaxTokens.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max tokens");
  });

  it("rejects a non-positive poll interval", async () => {
    setup();
    await mod.refresh();
    el.settingPollInterval.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Poll interval");
  });

  it("rejects a non-positive kill grace timeout", async () => {
    setup();
    await mod.refresh();
    el.settingKillGraceTimeout.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Kill grace timeout");
  });

  it("rejects a non-positive taskkill timeout", async () => {
    setup();
    await mod.refresh();
    el.settingTaskkillTimeout.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Taskkill timeout");
  });

  it("rejects a max write size below 1", async () => {
    setup();
    await mod.refresh();
    el.settingMaxWriteSize.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max write size");
  });

  it("rejects max edit hunks below 1", async () => {
    setup();
    await mod.refresh();
    el.settingMaxEditHunks.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max edit hunks");
  });

  it("rejects a board query limit below 1", async () => {
    setup();
    await mod.refresh();
    el.settingBoardQueryLimit.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Board query limit");
  });

  it("rejects a board search limit below 1", async () => {
    setup();
    await mod.refresh();
    el.settingBoardSearchLimit.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Board search limit");
  });

  it("sends the new tool settings in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingMaxTokens.value = "4096";
    el.settingPollInterval.value = "0.5";
    el.settingKillGraceTimeout.value = "2";
    el.settingTaskkillTimeout.value = "3";
    el.settingMaxWriteSize.value = "2048";
    el.settingMaxEditHunks.value = "10";
    el.settingBoardQueryLimit.value = "25";
    el.settingBoardSearchLimit.value = "5";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.maxTokens).toBe(4096);
    expect(fetchMock.lastBody.pollInterval).toBe(0.5);
    expect(fetchMock.lastBody.killGraceTimeout).toBe(2);
    expect(fetchMock.lastBody.taskkillTimeout).toBe(3);
    expect(fetchMock.lastBody.maxWriteSize).toBe(2048);
    expect(fetchMock.lastBody.maxEditHunks).toBe(10);
    expect(fetchMock.lastBody.boardQueryLimit).toBe(25);
    expect(fetchMock.lastBody.boardSearchLimit).toBe(5);
  });

  it("reports server-side errors in the message line", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", status: 400, body: { error: "bad value" } },
    ]);
    await mod.refresh();
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toBe("bad value");
    expect(el.settingsMessage.hasClass("error")).toBeTruthy();
  });

  it("the reset button restores the defaults", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "7";
    el.btnResetSettings.click();
    await flush();
    expect(el.settingMaxIterations.value).toBe("100");
    expect(el.settingsMessage.textContent).toContain("Defaults loaded");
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
      goals: dom.getElementById("goals-view"),
      feeder: dom.getElementById("feeder-view"),
      settings: dom.getElementById("settings-view"),
      chat: dom.getElementById("chat-view"),
      board: dom.getElementById("board-view"),
      logs: dom.getElementById("logs-view"),
    };
    const navButtons = dom.querySelectorAll("button");
    const nav = ctx.createNavModule({
      el: { views, navButtons },
      onShow: (view) => { if (view === "settings") mod.refresh(); },
    });
    nav.wire();
    nav.show("goals");
    nav.show("settings");
    await flush();
    const after = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/settings").length;
    expect(after).toBe(before + 1);
  });
});

run();
