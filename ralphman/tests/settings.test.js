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
  progressPromptLimit: 20000,
  promptFiles: ["AGENTS.md"],
  promptFileLimit: 8000,
  projectGuidanceHint: "The following files contain project conventions. Follow them when writing or editing code.",
  commandTimeout: 120,
  maxOutput: 102400,
  maxTokens: 16384,
  contextWindow: 128000,
  compactAtPercent: 80,
  pollInterval: 0.25,
  killGraceTimeout: 5,
  taskkillTimeout: 10,
  maxWriteSize: 1000000,
  maxEditHunks: 50,
  boardQueryLimit: 100,
  boardSearchLimit: 20,
  searchSkipDirs: [".git", "__pycache__", "node_modules", ".ralph"],
  searchContextLines: 5,
  searchMaxMatches: 20,
  searchLineMaxChars: 500,
  codeToolsEnabled: true,
  codeToolsMaxFileSize: 1000000,
  codeOutlineMaxEntries: 50,
  codeFindDefMaxResults: 20,
  codeFindDefMaxBytes: 102400,
  codeFindNodeMaxResults: 20,
  codeToolsDryRunDefault: false,
  codeEditNodeMaxReplacements: 50,
  interval: 1,
  verbose: true,
  chatSystemPrompt: "You are a helpful assistant.",
  chatDuplicateStopAt: 8,
  loopPrompt: "You are Ralph, an autonomous coding agent.",
  maxPipelineRounds: 5,
  reviewPipeline: [
    { name: "architecture", systemPrompt: "Review the architecture.",
      model: "", maxIterations: 20, maxSteps: 50 },
    { name: "code", systemPrompt: "Review the code.",
      model: "", maxIterations: 20, maxSteps: 50 },
  ],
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
      settingProgressPromptLimit: dom.getElementById("setting-progress-prompt-limit"),
      settingPromptFiles: dom.getElementById("setting-prompt-files"),
      settingPromptFileLimit: dom.getElementById("setting-prompt-file-limit"),
      settingProjectGuidanceHint: dom.getElementById("setting-project-guidance-hint"),
      settingCommandTimeout: dom.getElementById("setting-command-timeout"),
      settingMaxOutput: dom.getElementById("setting-max-output"),
      settingMaxTokens: dom.getElementById("setting-max-tokens"),
      settingContextWindow: dom.getElementById("setting-context-window"),
      settingCompactAtPercent: dom.getElementById("setting-compact-at-percent"),
      settingPollInterval: dom.getElementById("setting-poll-interval"),
      settingKillGraceTimeout: dom.getElementById("setting-kill-grace-timeout"),
      settingTaskkillTimeout: dom.getElementById("setting-taskkill-timeout"),
      settingMaxWriteSize: dom.getElementById("setting-max-write-size"),
      settingMaxEditHunks: dom.getElementById("setting-max-edit-hunks"),
      settingBoardQueryLimit: dom.getElementById("setting-board-query-limit"),
      settingBoardSearchLimit: dom.getElementById("setting-board-search-limit"),
      settingSearchSkipDirs: dom.getElementById("setting-search-skip-dirs"),
      settingSearchContextLines: dom.getElementById("setting-search-context-lines"),
      settingSearchMaxMatches: dom.getElementById("setting-search-max-matches"),
      settingSearchLineMaxChars: dom.getElementById("setting-search-line-max-chars"),
      settingCodeToolsEnabled: dom.getElementById("setting-code-tools-enabled"),
      settingCodeToolsMaxFileSize: dom.getElementById("setting-code-tools-max-file-size"),
      settingCodeOutlineMaxEntries: dom.getElementById("setting-code-outline-max-entries"),
      settingCodeFindDefMaxResults: dom.getElementById("setting-code-find-def-max-results"),
      settingCodeFindDefMaxBytes: dom.getElementById("setting-code-find-def-max-bytes"),
      settingCodeFindNodeMaxResults: dom.getElementById("setting-code-find-node-max-results"),
      settingCodeToolsDryRunDefault: dom.getElementById("setting-code-tools-dry-run-default"),
      settingCodeEditNodeMaxReplacements: dom.getElementById("setting-code-edit-node-max-replacements"),
      settingInterval: dom.getElementById("setting-interval"),
      settingVerbose: dom.getElementById("setting-verbose"),
      settingChatSystemPrompt: dom.getElementById("setting-chat-system-prompt"),
      settingChatDuplicateStopAt: dom.getElementById("setting-chat-duplicate-stop-at"),
      settingLoopPrompt: dom.getElementById("setting-loop-prompt"),
      settingMaxPipelineRounds: dom.getElementById("setting-max-pipeline-rounds"),
      pipelineSteps: dom.getElementById("pipeline-steps"),
      pipelineModifiedDot: dom.getElementById("pipeline-modified-dot"),
      btnAddPipelineStep: dom.getElementById("btn-add-pipeline-step"),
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
    mod = ctx.createSettingsModule({ api: ctx.api, el, document: dom });
    mod.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  // -- section grouping --------------------------------------------------

  const SECTION_HEADINGS = [
    "Model & API",
    "Loop budget",
    "Loop progress record",
    "Loop prompt",
    "Tool limits",
    "Search",
    "Code tools",
    "Command tool execution",
    "Chat",
    "Review",
  ];

  it("renders the form as labelled sections in order", () => {
    setup();
    const sections = Array.from(el.settingsForm.children).filter(
      (c) => c.hasClass("settings-section"));
    expect(sections).toHaveLength(10);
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
      "setting-verbose", "setting-progress-steps",
      "setting-progress-prompt-limit", "setting-command-timeout",
      "setting-max-output", "setting-max-write-size",
      "setting-max-edit-hunks", "setting-poll-interval",
      "setting-kill-grace-timeout", "setting-taskkill-timeout",
      "setting-chat-system-prompt", "setting-chat-duplicate-stop-at",
      "setting-board-query-limit", "setting-board-search-limit",
      "setting-search-skip-dirs", "setting-search-context-lines",
      "setting-search-max-matches", "setting-search-line-max-chars",
      "setting-code-tools-enabled", "setting-code-tools-max-file-size",
      "setting-code-outline-max-entries", "setting-code-find-def-max-results",
      "setting-code-find-def-max-bytes", "setting-code-find-node-max-results",
      "setting-code-tools-dry-run-default",
      "setting-code-edit-node-max-replacements",
      "setting-loop-prompt", "setting-max-pipeline-rounds",
    ];
    expect(fieldIds).toHaveLength(34);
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
      "setting-verbose", "setting-progress-steps",
      "setting-progress-prompt-limit", "setting-command-timeout",
      "setting-max-output", "setting-max-write-size",
      "setting-max-edit-hunks", "setting-poll-interval",
      "setting-kill-grace-timeout", "setting-taskkill-timeout",
      "setting-chat-system-prompt", "setting-chat-duplicate-stop-at",
      "setting-board-query-limit", "setting-board-search-limit",
      "setting-search-skip-dirs", "setting-search-context-lines",
      "setting-search-max-matches", "setting-search-line-max-chars",
      "setting-code-tools-enabled", "setting-code-tools-max-file-size",
      "setting-code-outline-max-entries", "setting-code-find-def-max-results",
      "setting-code-find-def-max-bytes", "setting-code-find-node-max-results",
      "setting-code-tools-dry-run-default",
      "setting-code-edit-node-max-replacements",
      "setting-loop-prompt", "setting-max-pipeline-rounds",
    ];
    expect(fieldIds).toHaveLength(34);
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
    expect(el.settingMaxPipelineRounds.value).toBe("5");
  });

  // -- review pipeline editor -------------------------------------------

  function pipelineRows() {
    return Array.from(el.pipelineSteps.children).filter(
      (c) => c.hasClass("pipeline-step"));
  }

  function pipelineHeader() {
    return Array.from(el.pipelineSteps.parentNode.children).find(
      (c) => c.hasClass("pipeline-header"));
  }

  it("renders a header row labelling the five columns", async () => {
    setup();
    await mod.refresh();
    const header = pipelineHeader();
    expect(header).toBeTruthy();
    const labels = Array.from(header.children).map((c) => c.textContent.trim());
    expect(labels.slice(0, 5)).toEqual([
      "Name", "System prompt", "Model", "Max iterations", "Max steps",
    ]);
    // The trailing action column has no label.
    expect(labels[5]).toBe("");
  });

  it("header and step rows share the same grid column count", async () => {
    setup();
    await mod.refresh();
    const header = pipelineHeader();
    const rows = pipelineRows();
    expect(rows.length > 0).toBe(true);
    // Header cells: 5 labels + 1 empty action cell; rows: 5 inputs +
    // 3 buttons. Both lay out on the shared six-column grid template.
    expect(header.children).toHaveLength(6);
    for (const row of rows) {
      expect(row.children).toHaveLength(8);
    }
  });

  it("every step input is identifiable via aria-label", async () => {
    setup();
    await mod.refresh();
    const row = pipelineRows()[0];
    const labels = Array.from(row.children)
      .filter((c) => c.tagName === "INPUT" || c.tagName === "TEXTAREA")
      .map((c) => c.getAttribute("aria-label"));
    expect(labels).toEqual([
      "Step name", "System prompt", "Model",
      "Max iterations", "Max steps",
    ]);
  });

  it("rows stay aligned with the headers after add/remove/reorder", async () => {
    setup();
    await mod.refresh();
    el.btnAddPipelineStep.click();
    expect(pipelineRows()).toHaveLength(3);
    Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-remove")).click();
    expect(pipelineRows()).toHaveLength(2);
    Array.from(pipelineRows()[1].children).find(
      (c) => c.hasClass("pipeline-step-up")).click();
    // The header row is untouched by pipeline re-renders.
    const header = pipelineHeader();
    expect(Array.from(header.children).map((c) => c.textContent.trim()).slice(0, 5))
      .toEqual(["Name", "System prompt", "Model",
        "Max iterations", "Max steps"]);
    // Every row still has the same cell structure as the header grid.
    for (const row of pipelineRows()) {
      expect(row.children).toHaveLength(8);
    }
  });

  it("renders one row per review pipeline step", async () => {
    setup();
    await mod.refresh();
    const rows = pipelineRows();
    expect(rows).toHaveLength(2);
    const nameInput = Array.from(rows[0].children).find(
      (c) => c.hasClass("pipeline-step-name"));
    expect(nameInput.value).toBe("architecture");
    const promptInput = Array.from(rows[1].children).find(
      (c) => c.hasClass("pipeline-step-prompt"));
    expect(promptInput.value).toBe("Review the code.");
  });

  it("the add button appends an empty step row", async () => {
    setup();
    await mod.refresh();
    el.btnAddPipelineStep.click();
    expect(pipelineRows()).toHaveLength(3);
    const nameInput = Array.from(pipelineRows()[2].children).find(
      (c) => c.hasClass("pipeline-step-name"));
    expect(nameInput.value).toBe("");
  });

  it("the remove button deletes a step", async () => {
    setup();
    await mod.refresh();
    const removeButton = Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-remove"));
    removeButton.click();
    expect(pipelineRows()).toHaveLength(1);
    const nameInput = Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-name"));
    expect(nameInput.value).toBe("code");
  });

  it("the up/down buttons reorder steps", async () => {
    setup();
    await mod.refresh();
    const downButton = Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-down"));
    downButton.click();
    const names = pipelineRows().map((row) => Array.from(row.children).find(
      (c) => c.hasClass("pipeline-step-name")).value);
    expect(names).toEqual(["code", "architecture"]);
  });

  it("re-render keeps the same pipeline row nodes for unchanged steps", async () => {
    setup();
    await mod.refresh();
    const before = pipelineRows();
    // Re-rendering the same pipeline (e.g. after a reorder that moves
    // nothing): the keyed render must reuse the existing row nodes
    // (identity preserved), not rebuild them. render() re-renders the
    // pipeline from the current settings; the steps keep their _key so
    // the rows are reconciled, not rebuilt.
    const steps = mod.state.pipeline.map((s) => Object.assign({}, s));
    mod.render(Object.assign({}, SETTINGS, { reviewPipeline: steps }));
    const after = pipelineRows();
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
  });

  it("adding, removing and reordering steps reconciles rows by key", async () => {
    setup();
    await mod.refresh();
    const [first, second] = pipelineRows();
    // Removing the first step: its row is dropped, the second survives.
    Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-remove")).click();
    let rows = pipelineRows();
    expect(rows).toHaveLength(1);
    expect(rows[0]).toBe(second);
    // Adding a step: the new row is appended, the existing one is kept.
    el.btnAddPipelineStep.click();
    rows = pipelineRows();
    expect(rows).toHaveLength(2);
    expect(rows[0]).toBe(second);
    // Reordering: the moved row keeps its identity, only the order changes.
    const added = rows[1];
    Array.from(rows[1].children).find(
      (c) => c.hasClass("pipeline-step-up")).click();
    rows = pipelineRows();
    expect(rows).toHaveLength(2);
    expect(rows[0]).toBe(added);
    expect(rows[1]).toBe(second);
  });

  it("edits to step fields flow into the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    const rows = pipelineRows();
    const nameInput = Array.from(rows[0].children).find(
      (c) => c.hasClass("pipeline-step-name"));
    nameInput.value = "  security  ";
    nameInput.dispatchEvent({ type: "input" });
    const modelInput = Array.from(rows[0].children).find(
      (c) => c.hasClass("pipeline-step-model"));
    modelInput.value = "m9";
    modelInput.dispatchEvent({ type: "input" });
    el.settingMaxPipelineRounds.value = "3";
    el.btnSaveSettings.click();
    await flush();
    const payload = fetchMock.lastBody;
    expect(payload.maxPipelineRounds).toBe(3);
    expect(payload.reviewPipeline[0].name).toBe("security");
    expect(payload.reviewPipeline[0].model).toBe("m9");
    expect(payload.reviewPipeline[1].name).toBe("code");
  });

  it("rejects a max pipeline rounds below 1", async () => {
    setup();
    await mod.refresh();
    el.settingMaxPipelineRounds.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max pipeline rounds");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects a pipeline step without a name", async () => {
    setup();
    await mod.refresh();
    el.btnAddPipelineStep.click();
    const promptInput = Array.from(pipelineRows()[2].children).find(
      (c) => c.hasClass("pipeline-step-prompt"));
    promptInput.value = "Do something.";
    promptInput.dispatchEvent({ type: "input" });
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("must have a name");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects a pipeline step without a system prompt", async () => {
    setup();
    await mod.refresh();
    el.btnAddPipelineStep.click();
    const nameInput = Array.from(pipelineRows()[2].children).find(
      (c) => c.hasClass("pipeline-step-name"));
    nameInput.value = "extra";
    nameInput.dispatchEvent({ type: "input" });
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("system prompt");
  });

  it("rejects a non-positive step cap", async () => {
    setup();
    await mod.refresh();
    const capsInput = Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-maxiterations"));
    capsInput.value = "0";
    capsInput.dispatchEvent({ type: "input" });
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("maxIterations");
  });

  it("an empty step cap is omitted from the payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    const capsInput = Array.from(pipelineRows()[0].children).find(
      (c) => c.hasClass("pipeline-step-maxiterations"));
    capsInput.value = "";
    capsInput.dispatchEvent({ type: "input" });
    el.btnSaveSettings.click();
    await flush();
    const step = fetchMock.lastBody.reviewPipeline[0];
    expect(step.maxIterations).toBeUndefined();
    expect(step.maxSteps).toBe(50);
  });

  it("the reset button restores the default pipeline", async () => {
    setup();
    await mod.refresh();
    el.btnAddPipelineStep.click();
    expect(pipelineRows()).toHaveLength(3);
    el.btnResetSettings.click();
    await flush();
    expect(pipelineRows()).toHaveLength(2);
    expect(el.settingMaxPipelineRounds.value).toBe("5");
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

  it("rejects a context window below 1", async () => {
    setup();
    await mod.refresh();
    el.settingContextWindow.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Context window");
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

  it("rejects a search context lines below 0", async () => {
    setup();
    await mod.refresh();
    el.settingSearchContextLines.value = "-1";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Search context lines");
  });

  it("rejects a search max matches below 1", async () => {
    setup();
    await mod.refresh();
    el.settingSearchMaxMatches.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Search max matches");
  });

  it("rejects a search line max chars below 50", async () => {
    setup();
    await mod.refresh();
    el.settingSearchLineMaxChars.value = "49";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Search line max chars");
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

  it("rejects a progress prompt limit below 1000", async () => {
    setup();
    await mod.refresh();
    el.settingProgressPromptLimit.value = "999";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Progress prompt limit");
  });

  it("rejects a compact at percent outside 1-100", async () => {
    setup();
    await mod.refresh();
    el.settingCompactAtPercent.value = "101";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Compact at percent must be between 1 and 100.");
  });

  it("accepts a progress prompt limit of exactly 1000", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingProgressPromptLimit.value = "1000";
    const ok = await mod.save();
    expect(ok).toBe(true);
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
    expect(fetchMock.lastBody.boardQueryLimit).toBe(25);
    expect(fetchMock.lastBody.boardSearchLimit).toBe(5);
    expect(fetchMock.lastBody.progressPromptLimit).toBe(30000);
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

  // -- modified markers --------------------------------------------------

  it("marks no field when every value equals the default", async () => {
    setup();
    await mod.refresh();
    const marked = el.settingsForm.findAll(
      (node) => node.hasClass("modified"));
    expect(marked).toHaveLength(0);
    expect(el.pipelineModifiedDot.hidden).toBe(true);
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

  it("marks the pipeline section when the step list differs", async () => {
    setup();
    await mod.refresh();
    expect(el.pipelineSteps.hasClass("modified")).toBe(false);
    expect(el.pipelineModifiedDot.hidden).toBe(true);
    el.btnAddPipelineStep.click();
    expect(el.pipelineSteps.hasClass("modified")).toBe(true);
    expect(el.pipelineModifiedDot.hidden).toBe(false);
    // Removing the added step again restores the default pipeline.
    Array.from(pipelineRows()[2].children).find(
      (c) => c.hasClass("pipeline-step-remove")).click();
    expect(el.pipelineSteps.hasClass("modified")).toBe(false);
    expect(el.pipelineModifiedDot.hidden).toBe(true);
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
      goals: dom.getElementById("goals-view"),
      feeder: dom.getElementById("feeder-view"),
      settings: dom.getElementById("settings-view"),
      chat: dom.getElementById("chat-view"),
      board: dom.getElementById("board-view"),
      logs: dom.getElementById("logs-view"),
    };
    const navButtons = dom.querySelectorAll("nav.side-nav button");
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
