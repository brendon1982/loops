"use strict";

// Tests for the settings view rendering: the form's structural pins
// (labelled sections in order, field-in-section membership, per-field
// hints), form population from GET /api/settings, save-payload
// assembly, the skills section, and the save button / reset flow.
// Load errors, refresh behavior, and modified markers live in
// settings-markers.test.js; the live config apply on save lives in
// settings-live-apply.test.js.
//
// Split from the former monolithic settings.test.js by surface area;
// shared boot/fixtures live in settings-test-helpers.js.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS, SKILL_ENTRIES } = helpers;

describe("Settings view: rendering", () => {
  // Per-boot handles; the local setup() wrapper captures them so the
  // test bodies keep the exact names from the monolith.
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

    const SECTION_HEADINGS = [
      "Model & API",
      "Loops",
      "Chat",
      "Agent",
      "Prompt injection",
      "Skills",
      "Tool limits",
      "Tool policy",
      "Compact Tool",
      "Search Tool",
      "Code tools",
      "Command tool",
      "Display options",
    ];
  
  

  // -- section grouping --------------------------------------------------
  it("renders the form as labelled sections in order", () => {
    setup();
    const sections = Array.from(el.settingsForm.children).filter(
      (c) => c.hasClass("settings-section"));
    expect(sections).toHaveLength(13);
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
      "setting-verbose",
      "setting-progress-steps",
      "setting-progress-prompt-limit", "setting-command-timeout",
      "setting-max-output", "setting-max-write-size",
      "setting-max-edit-hunks", "setting-read-image-max-size-mb",
      "setting-poll-interval",
      "setting-kill-grace-timeout", "setting-taskkill-timeout",
      "setting-chat-system-prompt",
      "setting-chat-image-max-size-mb",
      "setting-loop-thinking-level", "setting-chat-thinking-level",
      "setting-subagent-thinking-level",
      "setting-anthropic-thinking-budget-low",
      "setting-anthropic-thinking-budget-medium",
      "setting-anthropic-thinking-budget-high",
      "setting-board-query-limit", "setting-board-search-limit",
      "setting-board-tool-max-chars",
      "setting-tool-policy-ceiling-chars",
      "setting-tool-policy-ceiling-run-command",
      "setting-tool-policy-ceiling-compact",
      "setting-tool-policy-progress-read-chars",
      "setting-search-skip-dirs", "setting-search-context-lines",
      "setting-search-max-matches", "setting-search-line-max-chars",
      "setting-code-tools-max-file-size",
      "setting-code-outline-max-entries", "setting-code-search-def-max-results",
      "setting-code-search-def-max-bytes", "setting-code-search-node-max-results",
      "setting-code-edit-node-max-replacements",
      "setting-loop-prompt",
      "setting-skills-dir",
      "setting-compact-mode",
      "setting-date-format",
    ];
    expect(fieldIds).toHaveLength(46);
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
    // The hint now lives on the field component as its ``hint``
    // attribute (rendered inside the shadow DOM), so the pin reads
    // the attribute instead of walking light-DOM siblings.
    const fields = el.settingsForm.querySelectorAll("stylized-field");
    expect(fields.length > 0).toBe(true);
    for (const field of fields) {
      const id = field.attributes.id;
      expect(id).toBeTruthy();
      const inSection = sections.some((s) => s.find(
        (node) => node.attributes.id === id));
      expect(inSection).toBe(true);
      const hint = field.getAttribute("hint") || "";
      expect(hint.trim().length > 0).toBe(true);
      // One line only: no embedded newlines in the hint text.
      expect(hint).not.toContain("\n");
    }
  });

  it("the compact fields are grouped in the Compact Tool section", () => {
    setup();
    const compactTool = Array.from(el.settingsForm.children).find(
      (c) => c.hasClass("settings-section") && Array.from(c.children).some(
        (node) => node.tagName === "H3"
          && node.textContent.trim() === "Compact Tool"));
    const ids = ["setting-compact-summary-max-chars",
                 "setting-compact-mode"];
    const indexes = ids.map((id) => Array.from(compactTool.children).indexOf(
      dom.getElementById(id)));
    // Both compact fields sit in the same section, in document order,
    // with nothing wedged between them: each field is one
    // <stylized-field> child of the section, so consecutive fields
    // step by 1. Adjacent grouping, the same structural invariant the
    // one-line-hint pin relies on.
    expect(indexes[0] >= 0).toBe(true);
    expect(indexes[1]).toBe(indexes[0] + 1);
  });

  it("offers the three compact modes in the dropdown, strip first", () => {
    setup();
    // The <select> lives inside the field component's shadow DOM.
    const options = Array.from(el.settingCompactMode.control.children);
    expect(options).toHaveLength(3);
    // The default (``strip``) is the first option, matching the
    // built-in default in ralphman/settings/defaults.py.
    expect(options[0].attributes.value).toBe("strip");
    expect(options[1].attributes.value).toBe("placeholder");
    expect(options[2].attributes.value).toBe("truncate");
  });

  it("offers the date format choices in the dropdown, locale first", () => {
    setup();
    // The <select> lives inside the field component's shadow DOM.
    const options = Array.from(el.settingDateFormat.control.children);
    expect(options).toHaveLength(2);
    // The default ("" = browser locale) is the first option, matching
    // the built-in default in ralphman/settings/defaults.py.
    expect(options[0].attributes.value).toBe("");
    expect(options[1].attributes.value).toBe("iso");
  });

  it("base URL hint names the API key env var and no provider", () => {
    setup();
    const field = dom.getElementById("setting-base-url");
    const hint = field.getAttribute("hint") || "";
    // The hint must explain where the API key comes from, and must
    // stay provider-neutral: the endpoint serves every configured
    // provider, so no provider name may appear in the copy.
    expect(hint).toContain("RALPH_API_KEY");
    expect(hint.toLowerCase()).not.toContain("openai");
    expect(hint.toLowerCase()).not.toContain("anthropic");
  });

  it("progress steps hint explains the reservation/budget semantics", () => {
    setup();
    const field = dom.getElementById("setting-progress-steps");
    const text = (field.getAttribute("hint") || "").toLowerCase();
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
    expect(el.settingBoardToolMaxChars.value).toBe("32000");
    expect(el.settingSearchSkipDirs.value).toBe(".git, __pycache__, node_modules, .ralph");
    expect(el.settingSearchContextLines.value).toBe("5");
    expect(el.settingSearchMaxMatches.value).toBe("20");
    expect(el.settingSearchLineMaxChars.value).toBe("500");
    expect(el.settingInterval.value).toBe("1");
    expect(el.settingVerbose.value).toBe(true);
    expect(el.settingChatSystemPrompt.value).toBe("You are a helpful assistant.");
    expect(el.settingLoopPrompt.value).toBe("You are Ralph, an autonomous coding agent.");
  });

  it("edits to ordinary fields flow into the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingModel.value = "  gpt-edited  ";
    el.settingModel.control.dispatchEvent({ type: "input" });
    el.settingChatImageMaxSizeMB.value = "20";
    el.settingChatImageMaxSizeMB.control.dispatchEvent({ type: "input" });
    el.btnSaveSettings.click();
    await flush();
    const payload = fetchMock.lastBody;
    expect(payload.model).toBe("gpt-edited");
    expect(payload.chatImageMaxSizeMB).toBe(20);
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

  it("populates the date format dropdown from GET /api/settings", async () => {
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: Object.assign({}, SETTINGS,
          { dateFormat: "iso" }), defaults: SETTINGS } },
    ]);
    await mod.refresh();
    expect(el.settingDateFormat.value).toBe("iso");
  });

  it("sends dateFormat in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    expect(el.settingDateFormat.value).toBe("");
    el.settingDateFormat.value = "iso";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.dateFormat).toBe("iso");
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
    // The save outcome surfaces as a success toast, not the inline line.
    expect(toastTexts()[0]).toContain("Settings saved");
    expect(toastCards()[0].hasClass("success")).toBeTruthy();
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
    el.settingPollInterval.value = "0.5";
    el.settingKillGraceTimeout.value = "2";
    el.settingTaskkillTimeout.value = "3";
    el.settingMaxWriteSize.value = "2048";
    el.settingMaxEditHunks.value = "10";
    el.settingReadImageMaxSizeMB.value = "8";
    el.settingBoardQueryLimit.value = "25";
    el.settingBoardSearchLimit.value = "5";
    el.settingBoardToolMaxChars.value = "2000";
    el.settingProgressPromptLimit.value = "30000";
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.maxTokens).toBe(4096);
    expect(fetchMock.lastBody.contextWindow).toBe(64000);
    expect(fetchMock.lastBody.pollInterval).toBe(0.5);
    expect(fetchMock.lastBody.killGraceTimeout).toBe(2);
    expect(fetchMock.lastBody.taskkillTimeout).toBe(3);
    expect(fetchMock.lastBody.maxWriteSize).toBe(2048);
    expect(fetchMock.lastBody.maxEditHunks).toBe(10);
    expect(fetchMock.lastBody.readImageMaxSizeMB).toBe(8);
    expect(fetchMock.lastBody.boardQueryLimit).toBe(25);
    expect(fetchMock.lastBody.boardSearchLimit).toBe(5);
    expect(fetchMock.lastBody.boardToolMaxChars).toBe(2000);
    expect(fetchMock.lastBody.progressPromptLimit).toBe(30000);
  });

});

run();
