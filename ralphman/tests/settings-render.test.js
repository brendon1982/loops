"use strict";

// Tests for the settings view rendering: the form's structural pins
// (labelled sections in order, field-in-section membership, per-field
// hints), form population from GET /api/settings, save-payload
// assembly, the skills section, and the save button / reset flow.
// Load errors, refresh behavior, and modified markers live in
// settings-markers.test.js.
//
// Split from the former monolithic settings.test.js by surface area;
// shared boot/fixtures live in settings-test-helpers.js.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS, SKILL_ENTRIES } = helpers;

describe("Settings view: rendering", () => {
  // Per-boot handles; the local setup() wrapper captures them so the
  // test bodies keep the exact names from the monolith.
  let ctx, dom, el, mod, fetchMock;
  afterEach(afterEachHook);

  function setup(routes) {
    const handles = helpers.setup(routes);
    ctx = handles.ctx;
    dom = handles.dom;
    el = handles.el;
    mod = handles.mod;
    fetchMock = handles.fetchMock;
  }

    const SECTION_HEADINGS = [
      "Model & API",
      "Loop budget",
      "Loop progress record",
      "Loop prompt",
      "Prompt injection",
      "Tool limits",
      "Search",
      "Code tools",
      "Skills",
      "Command tool execution",
      "Chat",
    ];
  
  

  // -- section grouping --------------------------------------------------
  it("renders the form as labelled sections in order", () => {
    setup();
    const sections = Array.from(el.settingsForm.children).filter(
      (c) => c.hasClass("settings-section"));
    expect(sections).toHaveLength(11);
    const headings = sections.map((s) => Array.from(s.children).find(
      (c) => c.tagName === "H3").textContent.trim());
    expect(headings).toEqual(SECTION_HEADINGS);
  });

  it("every field lives inside a section", () => {
    setup();
    const sections = Array.from(el.settingsForm.children).filter(
      (c) => c.hasClass("settings-section"));
    const fieldIds = [
      "setting-model", "setting-base-url", "setting-max-tokens",
      "setting-max-iterations", "setting-max-steps", "setting-interval",
      "setting-verbose", "setting-duplicate-detection-enabled",
      "setting-progress-steps",
      "setting-progress-prompt-limit", "setting-command-timeout",
      "setting-max-output", "setting-max-write-size",
      "setting-max-edit-hunks", "setting-read-image-max-size-mb",
      "setting-poll-interval",
      "setting-kill-grace-timeout", "setting-taskkill-timeout",
      "setting-chat-system-prompt",
      "setting-chat-duplicate-detection-enabled",
      "setting-chat-duplicate-stop-at",
      "setting-chat-image-max-size-mb",
      "setting-board-query-limit", "setting-board-search-limit",
      "setting-search-skip-dirs", "setting-search-context-lines",
      "setting-search-max-matches", "setting-search-line-max-chars",
      "setting-code-tools-enabled", "setting-code-tools-max-file-size",
      "setting-code-outline-max-entries", "setting-code-search-def-max-results",
      "setting-code-search-def-max-bytes", "setting-code-search-node-max-results",
      "setting-code-tools-dry-run-default",
      "setting-code-edit-node-max-replacements",
      "setting-loop-prompt",
      "setting-skills-dir",
      "setting-compact-mode",
    ];
    expect(fieldIds).toHaveLength(39);
    for (const id of fieldIds) {
      const field = dom.getElementById(id);
      expect(field).toBeTruthy();
      const inSection = sections.some((s) => s.find(
        (node) => node.attributes.id === id));
      expect(inSection).toBe(true);
    }
  });

  it("every field has a one-line hint with non-empty text", () => {
    setup();
    const sections = Array.from(el.settingsForm.children).filter(
      (c) => c.hasClass("settings-section"));
    const fieldIds = [
      "setting-model", "setting-base-url", "setting-max-tokens",
      "setting-max-iterations", "setting-max-steps", "setting-interval",
      "setting-verbose", "setting-duplicate-detection-enabled",
      "setting-progress-steps",
      "setting-progress-prompt-limit", "setting-command-timeout",
      "setting-max-output", "setting-max-write-size",
      "setting-max-edit-hunks", "setting-read-image-max-size-mb",
      "setting-poll-interval",
      "setting-kill-grace-timeout", "setting-taskkill-timeout",
      "setting-chat-system-prompt",
      "setting-chat-duplicate-detection-enabled",
      "setting-chat-duplicate-stop-at",
      "setting-chat-image-max-size-mb",
      "setting-board-query-limit", "setting-board-search-limit",
      "setting-search-skip-dirs", "setting-search-context-lines",
      "setting-search-max-matches", "setting-search-line-max-chars",
      "setting-code-tools-enabled", "setting-code-tools-max-file-size",
      "setting-code-outline-max-entries", "setting-code-search-def-max-results",
      "setting-code-search-def-max-bytes", "setting-code-search-node-max-results",
      "setting-code-tools-dry-run-default",
      "setting-code-edit-node-max-replacements",
      "setting-loop-prompt",
      "setting-skills-dir",
      "setting-compact-mode",
    ];
    expect(fieldIds).toHaveLength(39);
    for (const id of fieldIds) {
      const field = dom.getElementById(id);
      const section = sections.find((s) => s.find(
        (node) => node.attributes.id === id));
      const index = Array.from(section.children).indexOf(field);
      const hint = section.children[index + 1];
      expect(hint).toBeTruthy();
      expect(hint.hasClass("hint")).toBe(true);
      expect(hint.textContent.trim().length > 0).toBe(true);
      // One line only: no embedded newlines in the hint text.
      expect(hint.textContent).not.toContain("\n");
    }
  });

  it("the compact fields are grouped in the Model & API section", () => {
    setup();
    const modelApi = Array.from(el.settingsForm.children).find(
      (c) => c.hasClass("settings-section") && Array.from(c.children).some(
        (node) => node.tagName === "H3"
          && node.textContent.trim() === "Model & API"));
    const ids = ["setting-compact-at-percent", "setting-compact-summary-max-chars",
                 "setting-compact-mode"];
    const indexes = ids.map((id) => Array.from(modelApi.children).indexOf(
      dom.getElementById(id)));
    // All three compact fields sit in the same section, in document
    // order, with no other field wedged between them: each label +
    // control + hint is a fixed 3-child group, so the fields step by 3
    // (the <select>'s <option> children live inside it, not in the
    // section). Adjacent-label grouping, the same structural invariant
    // the one-line-hint pin relies on.
    expect(indexes[0] >= 0).toBe(true);
    expect(indexes[1]).toBe(indexes[0] + 3);
    expect(indexes[2]).toBe(indexes[1] + 3);
  });

  it("offers the three compact modes in the dropdown, strip first", () => {
    setup();
    const options = Array.from(el.settingCompactMode.children).filter(
      (c) => c.tagName === "OPTION");
    expect(options).toHaveLength(3);
    // The default (``strip``) is the first option, matching the
    // built-in default in ralphman/settings/defaults.py.
    expect(options[0].attributes.value).toBe("strip");
    expect(options[1].attributes.value).toBe("placeholder");
    expect(options[2].attributes.value).toBe("truncate");
  });

  it("progress steps hint explains the reservation/budget semantics", () => {
    setup();
    const section = Array.from(el.settingsForm.children).find(
      (c) => c.hasClass("settings-section")
        && c.find((node) => node.attributes.id === "setting-progress-steps"));
    const field = dom.getElementById("setting-progress-steps");
    const hint = section.children[Array.from(section.children).indexOf(field) + 1];
    const text = hint.textContent.toLowerCase();
    // It is a reservation/budget, not merely "steps spent writing progress".
    expect(text).toContain("budget");
    expect(text).toContain("reserved");
  });

  it("has a side menu item called Settings", () => {
    setup();
    const button = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "settings");
    expect(button).toBeTruthy();
    expect(button.textContent.trim()).toBe("Settings");
  });


  // -- form population / save payload ---------------------------------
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
    expect(el.settingContextWindow.value).toBe("128000");
    expect(el.settingPollInterval.value).toBe("0.25");
    expect(el.settingKillGraceTimeout.value).toBe("5");
    expect(el.settingTaskkillTimeout.value).toBe("10");
    expect(el.settingMaxWriteSize.value).toBe("1000000");
    expect(el.settingMaxEditHunks.value).toBe("50");
    expect(el.settingBoardQueryLimit.value).toBe("100");
    expect(el.settingBoardSearchLimit.value).toBe("20");
    expect(el.settingSearchSkipDirs.value).toBe(".git, __pycache__, node_modules, .ralph");
    expect(el.settingSearchContextLines.value).toBe("5");
    expect(el.settingSearchMaxMatches.value).toBe("20");
    expect(el.settingSearchLineMaxChars.value).toBe("500");
    expect(el.settingInterval.value).toBe("1");
    expect(el.settingVerbose.checked).toBe(true);
    expect(el.settingChatSystemPrompt.value).toBe("You are a helpful assistant.");
    expect(el.settingChatDuplicateStopAt.value).toBe("8");
    expect(el.settingLoopPrompt.value).toBe("You are Ralph, an autonomous coding agent.");
  });

  it("edits to ordinary fields flow into the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingModel.value = "  gpt-edited  ";
    el.settingModel.dispatchEvent({ type: "input" });
    el.settingChatDuplicateStopAt.value = "12";
    el.settingChatDuplicateStopAt.dispatchEvent({ type: "input" });
    el.btnSaveSettings.click();
    await flush();
    const payload = fetchMock.lastBody;
    expect(payload.model).toBe("gpt-edited");
    expect(payload.chatDuplicateStopAt).toBe(12);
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
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingLoopPrompt.value = "  Trim me.  ";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.loopPrompt).toBe("Trim me.");
  });

  it("sends duplicateDetectionEnabled in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingDuplicateDetectionEnabled.checked = false;
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.duplicateDetectionEnabled).toBe(false);
  });

  // The skills section tests (Chat/Loop columns, per-consumer save
  // shape) live in settings-skills.test.js.

  // -- save button / reset ---------------------------------------------
  it("sends chatSystemPrompt in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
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

  it("sends progressSteps in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingProgressSteps.value = "8";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.progressSteps).toBe(8);
  });

  it("sends chatDuplicateStopAt in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingChatDuplicateStopAt.value = "12";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.chatDuplicateStopAt).toBe(12);
  });

  it("sends chatDuplicateDetectionEnabled in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingChatDuplicateDetectionEnabled.checked = false;
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.chatDuplicateDetectionEnabled).toBe(false);
  });

  it("sends chatImageMaxSizeMB in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingChatImageMaxSizeMB.value = "20";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.chatImageMaxSizeMB).toBe(20);
  });

  it("accepts an empty search skip dirs list", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingSearchSkipDirs.value = "";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.searchSkipDirs).toEqual([]);
  });

  it("sends the search settings in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingSearchSkipDirs.value = ".git, logs";
    el.settingSearchContextLines.value = "2";
    el.settingSearchMaxMatches.value = "5";
    el.settingSearchLineMaxChars.value = "120";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.searchSkipDirs).toEqual([".git", "logs"]);
    expect(fetchMock.lastBody.searchContextLines).toBe(2);
    expect(fetchMock.lastBody.searchMaxMatches).toBe(5);
    expect(fetchMock.lastBody.searchLineMaxChars).toBe(120);
  });

  it("sends compactSummaryMaxChars in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    expect(el.settingCompactSummaryMaxChars.value).toBe("8000");
    el.settingCompactSummaryMaxChars.value = "12000";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.compactSummaryMaxChars).toBe(12000);
  });

  it("populates the compact mode dropdown from GET /api/settings", async () => {
    for (const mode of ["placeholder", "truncate"]) {
      setup([
        { method: "GET", url: "/api/settings",
          body: { settings: Object.assign({}, SETTINGS,
            { compactMode: mode }),
            defaults: SETTINGS } },
      ]);
      await mod.refresh();
      expect(el.settingCompactMode.value).toBe(mode);
    }
  });

  it("sends compactMode in the save payload", async () => {
    for (const mode of ["placeholder", "truncate"]) {
      setup([
        { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
        { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
      ]);
      await mod.refresh();
      el.settingCompactMode.value = mode;
      const ok = await mod.save();
      expect(ok).toBe(true);
      expect(fetchMock.lastBody.compactMode).toBe(mode);
    }
  });

  it("sends the new tool settings in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingMaxTokens.value = "4096";
    el.settingContextWindow.value = "64000";
    el.settingCompactAtPercent.value = "75";
    el.settingPollInterval.value = "0.5";
    el.settingKillGraceTimeout.value = "2";
    el.settingTaskkillTimeout.value = "3";
    el.settingMaxWriteSize.value = "2048";
    el.settingMaxEditHunks.value = "10";
    el.settingReadImageMaxSizeMB.value = "8";
    el.settingBoardQueryLimit.value = "25";
    el.settingBoardSearchLimit.value = "5";
    el.settingProgressPromptLimit.value = "30000";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.maxTokens).toBe(4096);
    expect(fetchMock.lastBody.contextWindow).toBe(64000);
    expect(fetchMock.lastBody.compactAtPercent).toBe(75);
    expect(fetchMock.lastBody.pollInterval).toBe(0.5);
    expect(fetchMock.lastBody.killGraceTimeout).toBe(2);
    expect(fetchMock.lastBody.taskkillTimeout).toBe(3);
    expect(fetchMock.lastBody.maxWriteSize).toBe(2048);
    expect(fetchMock.lastBody.maxEditHunks).toBe(10);
    expect(fetchMock.lastBody.readImageMaxSizeMB).toBe(8);
    expect(fetchMock.lastBody.boardQueryLimit).toBe(25);
    expect(fetchMock.lastBody.boardSearchLimit).toBe(5);
    expect(fetchMock.lastBody.progressPromptLimit).toBe(30000);
  });

});

run();
