"use strict";

// Shared fixtures and boot helper for the settings view test files
// (settings-render, settings-validation). Extracted from the former
// monolithic settings.test.js so every split file boots the settings
// module the same way; the fixtures are identical to the originals.
// setup() returns its live handles; each module captures them into
// module-level lets so test bodies keep the exact names from the
// monolith.

const { buildDom, installFetch, expect } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();


const SETTINGS = {
  model: "gpt-test",
  provider: "openai-compatible",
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
  loopThinkingLevel: "auto",
  chatThinkingLevel: "auto",
  subagentThinkingLevel: "auto",
  anthropicThinkingBudgetLow: 2048,
  anthropicThinkingBudgetMedium: 8192,
  anthropicThinkingBudgetHigh: 16384,
  compactSummaryMaxChars: 8000,
  compactMode: "strip",
  dateFormat: "",
  pollInterval: 0.25,
  killGraceTimeout: 5,
  taskkillTimeout: 10,
  maxWriteSize: 1000000,
  maxEditHunks: 50,
  readImageMaxSizeMB: 10,
  boardQueryLimit: 100,
  boardSearchLimit: 20,
  boardToolMaxChars: 32000,
  // The toolPolicy block's default shape (matches
  // ralphman/settings/defaults.py DEFAULTS): the per-tool override
  // map is empty by default, so the run_command field renders empty
  // (the flat key is its fallback ceiling). There is no UI field for
  // the block's tools.compact key (output truncation only; the flat
  // compact summary setting is the tool's input cap).
  toolPolicy: {
    resultCeiling: { chars: 32000, tools: {} },
    progressRead: { chars: 102400 },
  },
  searchSkipDirs: [".git", "__pycache__", "node_modules", ".ralph"],
  searchContextLines: 5,
  searchMaxMatches: 20,
  searchLineMaxChars: 500,
  codeToolsMaxFileSize: 1000000,
  codeOutlineMaxEntries: 50,
  codeSearchDefMaxResults: 20,
  codeSearchDefMaxBytes: 102400,
  codeSearchNodeMaxResults: 20,
  codeEditNodeMaxReplacements: 50,
  interval: 1,
  verbose: true,
  chatSystemPrompt: "You are a helpful assistant.",
  chatImageMaxSizeMB: 10,
  loopPrompt: "You are Ralph, an autonomous coding agent.",
  skillsDir: ".skills",
};

// The default /api/skills listing used by the test routes: one skill
// enabled for every consumer, and one built-in that is on for chat but
// off for the loop (the loop default-off board-orchestration skill)
// and off for the subagent (every built-in ships off there). The
// per-consumer ``enabled_chat`` / ``enabled_loop`` / ``enabled_subagent``
// flags seed the row checkboxes (see settings-skills.test.js).
const SKILL_ENTRIES = [
  { name: "deploy-checklist", description: "Steps before a deploy.",
    origin: "workspace", enabled_chat: true, enabled_loop: true,
    enabled_subagent: true },
  { name: "goal-drafting", description: "How to draft a goal.",
    origin: "built-in", enabled_chat: true, enabled_loop: false,
    enabled_subagent: false },
];
let ctx, dom, el, mod, fetchMock, toastTimers;

  // A queue-based toast timer shim: schedule() records a closure,
  // fire() drains it (like a timer elapsing) — the toast.test.js /
  // chat-test-helpers.js pattern. Installed per boot BEFORE buildDom
  // so no toast ever waits on a real timer.
  function makeToastTimerShim() {
    const queue = [];
    return {
      schedule(fn) { queue.push(fn); },
      cancel(fn) {
        const i = queue.indexOf(fn);
        if (i !== -1) queue.splice(i, 1);
      },
      fire() {
        const batch = queue.splice(0);
        for (const fn of batch) fn();
      },
      pending() { return queue.length; },
    };
  }

  function setup(routes) {
    // Boot order matters for the custom-element classes: the modules
    // load FIRST so the shared registry holds the real classes, then
    // buildDom upgrades the markup's custom elements (constructing them
    // while the context's document global is still unset —
    // <stylized-field> defers its build). The fake document is
    // installed afterwards, and a configure pass completes every
    // deferred field build (same seam as the workspaces tests).
    ctx = loadClientModules();
    toastTimers = makeToastTimerShim();
    // Install the shim BEFORE buildDom so the <toast-host> upgrade
    // picks it up; the hook is resolved per toast anyway.
    ctx.window._toastScheduler = toastTimers.schedule;
    ctx.window._toastCanceller = toastTimers.cancel;
    dom = buildDom(INDEX_HTML);
    ctx.document = dom;
    // The buildDom upgrade walk constructs the <stylized-field> elements
    // while ctx.document is still unset, so each field defers its build;
    // now that the fake document is installed, a configure pass
    // completes every deferred build (same seam as the workspaces tests).
    for (const field of dom.querySelectorAll("stylized-field")) {
      field.configure();
    }
    el = {
      settingsForm: dom.getElementById("settings-form"),
      settingModel: dom.getElementById("setting-model"),
      settingProvider: dom.getElementById("setting-provider"),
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
      settingAnthropicThinkingBudgetLow: dom.getElementById("setting-anthropic-thinking-budget-low"),
      settingAnthropicThinkingBudgetMedium: dom.getElementById("setting-anthropic-thinking-budget-medium"),
      settingAnthropicThinkingBudgetHigh: dom.getElementById("setting-anthropic-thinking-budget-high"),
      settingCompactSummaryMaxChars: dom.getElementById("setting-compact-summary-max-chars"),
      settingCompactMode: dom.getElementById("setting-compact-mode"),
      settingDateFormat: dom.getElementById("setting-date-format"),
      settingPollInterval: dom.getElementById("setting-poll-interval"),
      settingKillGraceTimeout: dom.getElementById("setting-kill-grace-timeout"),
      settingTaskkillTimeout: dom.getElementById("setting-taskkill-timeout"),
      settingMaxWriteSize: dom.getElementById("setting-max-write-size"),
      settingMaxEditHunks: dom.getElementById("setting-max-edit-hunks"),
      settingReadImageMaxSizeMB: dom.getElementById("setting-read-image-max-size-mb"),
      settingBoardQueryLimit: dom.getElementById("setting-board-query-limit"),
      settingBoardSearchLimit: dom.getElementById("setting-board-search-limit"),
      settingBoardToolMaxChars: dom.getElementById("setting-board-tool-max-chars"),
      settingToolPolicyCeilingChars: dom.getElementById("setting-tool-policy-ceiling-chars"),
      settingToolPolicyCeilingRunCommand: dom.getElementById("setting-tool-policy-ceiling-run-command"),
      settingToolPolicyProgressReadChars: dom.getElementById("setting-tool-policy-progress-read-chars"),
      settingSearchSkipDirs: dom.getElementById("setting-search-skip-dirs"),
      settingSearchContextLines: dom.getElementById("setting-search-context-lines"),
      settingSearchMaxMatches: dom.getElementById("setting-search-max-matches"),
      settingSearchLineMaxChars: dom.getElementById("setting-search-line-max-chars"),
      settingCodeToolsMaxFileSize: dom.getElementById("setting-code-tools-max-file-size"),
      settingCodeOutlineMaxEntries: dom.getElementById("setting-code-outline-max-entries"),
      settingCodeSearchDefMaxResults: dom.getElementById("setting-code-search-def-max-results"),
      settingCodeSearchDefMaxBytes: dom.getElementById("setting-code-search-def-max-bytes"),
      settingCodeSearchNodeMaxResults: dom.getElementById("setting-code-search-node-max-results"),
      settingCodeEditNodeMaxReplacements: dom.getElementById("setting-code-edit-node-max-replacements"),
      settingLoopThinkingLevel: dom.getElementById("setting-loop-thinking-level"),
      settingChatThinkingLevel: dom.getElementById("setting-chat-thinking-level"),
      settingSubagentThinkingLevel: dom.getElementById("setting-subagent-thinking-level"),
      settingInterval: dom.getElementById("setting-interval"),
      settingVerbose: dom.getElementById("setting-verbose"),
      settingChatSystemPrompt: dom.getElementById("setting-chat-system-prompt"),
      settingChatImageMaxSizeMB: dom.getElementById("setting-chat-image-max-size-mb"),
      settingLoopPrompt: dom.getElementById("setting-loop-prompt"),
      settingSkillsDir: dom.getElementById("setting-skills-dir"),
      settingSkills: dom.getElementById("setting-skills"),
      settingsMessage: dom.getElementById("settings-message"),
      btnSaveSettings: dom.getElementById("btn-save-settings"),
      btnResetSettings: dom.getElementById("btn-reset-settings"),
    };
    fetchMock = installFetch(routes || [
      { method: "GET", url: "/api/settings",
        body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "GET", url: "/api/skills", body: { skills: SKILL_ENTRIES } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({
          ok: true,
          settings: JSON.parse((options && options.body) || "{}"),
        }) },
    ]);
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
  return { ctx, dom, el, mod, fetchMock, toastCards, toastTexts };
}

// Per-test hook: restores the fake fetch installed by setup().
// Modules register this inside their describe block via the harness
// afterEach() -- it cannot be registered here at module top level.
function afterEachHook() { if (fetchMock) fetchMock.restore(); }

  // Shared scaffolding for the "rejects <field>" validation tests: set a
  // bad value on a settings field, save, and expect a client-side error.
  async function expectRejected(settingEl, badValue, expectedMessage,
                                { noPost = false } = {}) {
    setup();
    await mod.refresh();
    el[settingEl].value = badValue;
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain(expectedMessage);
    if (noPost) {
      const saveCall = fetchMock.calls.find((c) => c.method === "POST");
      expect(saveCall).toBeFalsy();
    }
  }
// The toast cards currently in the host's shadow stack (oldest first),
// and their texts — the assertion surface for migrated outcome messages.
// Returned from setup() alongside the handles so a test destructures
// them in one go.
function toastCards() {
  const host = dom.querySelector("toast-host");
  return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
}

function toastTexts() {
  return Array.prototype.map.call(toastCards(), (card) =>
    card.querySelector(".toast-text").textContent);
}

module.exports = {
  INDEX_HTML, SETTINGS, SKILL_ENTRIES, setup, afterEachHook, expectRejected,
  get toastTimers() { return toastTimers; },
};
