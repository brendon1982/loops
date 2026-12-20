"use strict";

// Tests for the settings view rendering and behavior: the form's
// structural pins (labelled sections in order, field-in-section
// membership, per-field hints), form population from GET /api/settings,
// save-payload assembly, the skills section, load/save/reset message
// lines, modified markers, and the load/refresh contracts.
//
// Split from the former monolithic settings.test.js by surface area;
// shared boot/fixtures live in settings-test-helpers.js. Every test
// moved verbatim.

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
    ];
    expect(fieldIds).toHaveLength(37);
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
    ];
    expect(fieldIds).toHaveLength(37);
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingDuplicateDetectionEnabled.checked = false;
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.duplicateDetectionEnabled).toBe(false);
  });

  // -- skills section -------------------------------------------------


  // -- skills section -------------------------------------------------
  it("renders a row per skill from GET /api/skills", async () => {
    setup();
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("deploy-checklist");
    expect(rows[0].textContent).toContain("workspace");
    expect(rows[1].textContent).toContain("goal-drafting");
    expect(rows[1].textContent).toContain("built-in");
    // Enabled skills are plain rows; disabled ones carry the "disabled"
    // class (visibly muted) but stay listed so they can be re-enabled.
    expect(rows[0].hasClass("disabled")).toBe(false);
    expect(rows[1].hasClass("disabled")).toBe(true);
    const boxes = rows.map((row) => row.querySelector("input"));
    expect(boxes[0].checked).toBe(true);
    expect(boxes[1].checked).toBe(false);
  });

  it("toggling a skill checkbox persists the skills map on save", async () => {
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "GET", url: "/api/skills", body: { skills: SKILL_ENTRIES } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({
          ok: true,
          settings: JSON.parse((options && options.body) || "{}"),
        }) },
    ]);
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    // Disable the enabled skill.
    const box = rows[0].querySelector("input");
    box.checked = false;
    box.dispatchEvent({ type: "change" });
    expect(rows[0].hasClass("disabled")).toBe(true);
    el.btnSaveSettings.click();
    await flush();
    const payload = fetchMock.lastBody;
    expect(payload.skills["deploy-checklist"]).toBe(false);
    // Absent names mean enabled: an untouched enabled skill is not
    // forced into the map.
    expect(payload.skills["goal-drafting"]).toBeUndefined();
  });

  it("keeps a disabled skill that is no longer resolvable across save", async () => {
    // The settings carry an entry for a skill the listing no longer
    // knows (e.g. a built-in renamed in a future release): the row is
    // still rendered (disabled) and the entry survives a save.
    const custom = Object.assign({}, SETTINGS,
      { skills: { "renamed-away": false } });
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: custom, defaults: custom } },
      { method: "GET", url: "/api/skills",
        body: { skills: [{ name: "deploy-checklist",
          description: "", origin: "workspace", enabled: true }] } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({
          ok: true,
          settings: JSON.parse((options && options.body) || "{}"),
        }) },
    ]);
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("deploy-checklist");
    expect(rows[1].textContent).toContain("renamed-away");
    expect(rows[1].hasClass("disabled")).toBe(true);
    el.btnSaveSettings.click();
    await flush();
    expect(fetchMock.lastBody.skills["renamed-away"]).toBe(false);
  });


  // -- save button / reset ---------------------------------------------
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

  it("sends chatDuplicateDetectionEnabled in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    expect(el.settingCompactSummaryMaxChars.value).toBe("8000");
    el.settingCompactSummaryMaxChars.value = "12000";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.compactSummaryMaxChars).toBe(12000);
  });

  it("sends the new tool settings in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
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


  // -- load errors / refresh behavior ----------------------------------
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


  // -- modified markers --------------------------------------------------
  it("marks no field when every value equals the default", async () => {
    setup();
    await mod.refresh();
    const marked = el.settingsForm.findAll(
      (node) => node.hasClass("modified"));
    expect(marked).toHaveLength(0);
  });

  it("marks a field whose value differs from the default", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "10";
    el.settingMaxIterations.dispatchEvent({ type: "input" });
    expect(el.settingMaxIterations.hasClass("modified")).toBe(true);
  });

  it("unmarks the field again when the edit is reverted", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "10";
    el.settingMaxIterations.dispatchEvent({ type: "input" });
    expect(el.settingMaxIterations.hasClass("modified")).toBe(true);
    el.settingMaxIterations.value = "100";
    el.settingMaxIterations.dispatchEvent({ type: "input" });
    expect(el.settingMaxIterations.hasClass("modified")).toBe(false);
  });

  it("marks text fields by trimmed string and checkboxes by boolean", async () => {
    setup();
    await mod.refresh();
    // Whitespace-only edits do not count as modified for text fields.
    el.settingModel.value = "  gpt-test  ";
    el.settingModel.dispatchEvent({ type: "input" });
    expect(el.settingModel.hasClass("modified")).toBe(false);
    el.settingModel.value = "other-model";
    el.settingModel.dispatchEvent({ type: "input" });
    expect(el.settingModel.hasClass("modified")).toBe(true);
    // Checkbox: toggling marks, toggling back unmarks.
    el.settingVerbose.checked = false;
    el.settingVerbose.dispatchEvent({ type: "change" });
    expect(el.settingVerbose.hasClass("modified")).toBe(true);
    el.settingVerbose.checked = true;
    el.settingVerbose.dispatchEvent({ type: "change" });
    expect(el.settingVerbose.hasClass("modified")).toBe(false);
  });

  it("marks the big textareas by trimmed text", async () => {
    setup();
    await mod.refresh();
    el.settingLoopPrompt.value = "  " + SETTINGS.loopPrompt + "  ";
    el.settingLoopPrompt.dispatchEvent({ type: "input" });
    expect(el.settingLoopPrompt.hasClass("modified")).toBe(false);
    el.settingLoopPrompt.value = "Something else entirely.";
    el.settingLoopPrompt.dispatchEvent({ type: "input" });
    expect(el.settingLoopPrompt.hasClass("modified")).toBe(true);
    el.settingChatSystemPrompt.value = "Be terse.";
    el.settingChatSystemPrompt.dispatchEvent({ type: "input" });
    expect(el.settingChatSystemPrompt.hasClass("modified")).toBe(true);
  });

  it("reset marks exactly the fields that changed", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "10";
    el.settingMaxIterations.dispatchEvent({ type: "input" });
    el.settingModel.value = "custom";
    el.settingModel.dispatchEvent({ type: "input" });
    el.btnResetSettings.click();
    await flush();
    // The changed fields are back to their defaults: unmarked.
    expect(el.settingMaxIterations.hasClass("modified")).toBe(false);
    expect(el.settingModel.hasClass("modified")).toBe(false);
    // No field is marked after a reset.
    const marked = el.settingsForm.findAll(
      (node) => node.hasClass("modified"));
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
