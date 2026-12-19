"use strict";

// Settings view: loads the loop settings from the server, renders them in
// a form, validates client-side (same rules as the server) and saves them.
// Changes apply to the next loop: the loop re-reads settings.json when
// it starts.

function createSettingsModule(deps) {
  const { api } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    settingsForm: byId("settings-form"),
    settingModel: byId("setting-model"),
    settingProvider: byId("setting-provider"),
    settingBaseUrl: byId("setting-base-url"),
    settingMaxIterations: byId("setting-max-iterations"),
    settingMaxSteps: byId("setting-max-steps"),
    settingProgressSteps: byId("setting-progress-steps"),
    settingProgressPromptLimit: byId("setting-progress-prompt-limit"),
    settingPromptFiles: byId("setting-prompt-files"),
    settingPromptFileLimit: byId("setting-prompt-file-limit"),
    settingProjectGuidanceHint: byId("setting-project-guidance-hint"),
    settingCommandTimeout: byId("setting-command-timeout"),
    settingMaxOutput: byId("setting-max-output"),
    settingMaxTokens: byId("setting-max-tokens"),
    settingContextWindow: byId("setting-context-window"),
    settingCompactAtPercent: byId("setting-compact-at-percent"),
    settingCompactSummaryMaxChars: byId("setting-compact-summary-max-chars"),
    settingPollInterval: byId("setting-poll-interval"),
    settingKillGraceTimeout: byId("setting-kill-grace-timeout"),
    settingTaskkillTimeout: byId("setting-taskkill-timeout"),
    settingMaxWriteSize: byId("setting-max-write-size"),
    settingMaxEditHunks: byId("setting-max-edit-hunks"),
    settingReadImageMaxSizeMB: byId("setting-read-image-max-size-mb"),
    settingBoardQueryLimit: byId("setting-board-query-limit"),
    settingBoardSearchLimit: byId("setting-board-search-limit"),
    settingSearchSkipDirs: byId("setting-search-skip-dirs"),
    settingSearchContextLines: byId("setting-search-context-lines"),
    settingSearchMaxMatches: byId("setting-search-max-matches"),
    settingSearchLineMaxChars: byId("setting-search-line-max-chars"),
    settingCodeToolsEnabled: byId("setting-code-tools-enabled"),
    settingCodeToolsMaxFileSize: byId("setting-code-tools-max-file-size"),
    settingCodeOutlineMaxEntries: byId("setting-code-outline-max-entries"),
    settingCodeSearchDefMaxResults: byId("setting-code-search-def-max-results"),
    settingCodeSearchDefMaxBytes: byId("setting-code-search-def-max-bytes"),
    settingCodeSearchNodeMaxResults: byId("setting-code-search-node-max-results"),
    settingCodeToolsDryRunDefault: byId("setting-code-tools-dry-run-default"),
    settingCodeEditNodeMaxReplacements: byId(
      "setting-code-edit-node-max-replacements"),
    settingInterval: byId("setting-interval"),
    settingVerbose: byId("setting-verbose"),
    settingDuplicateDetectionEnabled: byId(
      "setting-duplicate-detection-enabled"),
    settingChatDuplicateDetectionEnabled: byId(
      "setting-chat-duplicate-detection-enabled"),
    settingChatSystemPrompt: byId("setting-chat-system-prompt"),
    settingChatDuplicateStopAt: byId("setting-chat-duplicate-stop-at"),
    settingChatImageMaxSizeMB: byId("setting-chat-image-max-size-mb"),
    settingLoopPrompt: byId("setting-loop-prompt"),
    settingSkills: byId("setting-skills"),
    settingsMessage: byId("settings-message"),
    btnSaveSettings: byId("btn-save-settings"),
    btnResetSettings: byId("btn-reset-settings"),
  };

  const state = {
    settings: null,
    defaults: null,
    // Skill name -> enabled flag map (the ``skills`` settings key).
    // Seeded from the loaded settings; a name absent from the settings
    // map is enabled. Entries whose name is not currently resolvable
    // (e.g. a disabled built-in renamed in a future release) stay in
    // this map so a save round-trip never drops them.
    skills: {},
  };

  // Fields compared against the built-in defaults to decide whether the
  // form shows a "modified" marker. Each entry: [el key, settings key,
  // kind] where kind is "text" (trimmed string compare), "number"
  // (numeric compare) or "bool" (checkbox).
  const MODIFIED_FIELD_SPECS = [
    ["settingModel", "model", "text"],
    ["settingProvider", "provider", "text"],
    ["settingBaseUrl", "baseUrl", "text"],
    ["settingMaxIterations", "maxIterations", "number"],
    ["settingMaxSteps", "maxSteps", "number"],
    ["settingProgressSteps", "progressSteps", "number"],
    ["settingProgressPromptLimit", "progressPromptLimit", "number"],
    ["settingPromptFiles", "promptFiles", "list"],
    ["settingPromptFileLimit", "promptFileLimit", "number"],
    ["settingProjectGuidanceHint", "projectGuidanceHint", "text"],
    ["settingCommandTimeout", "commandTimeout", "number"],
    ["settingMaxOutput", "maxOutput", "number"],
    ["settingMaxTokens", "maxTokens", "number"],
    ["settingContextWindow", "contextWindow", "number"],
    ["settingCompactAtPercent", "compactAtPercent", "number"],
    ["settingCompactSummaryMaxChars", "compactSummaryMaxChars", "number"],
    ["settingPollInterval", "pollInterval", "number"],
    ["settingKillGraceTimeout", "killGraceTimeout", "number"],
    ["settingTaskkillTimeout", "taskkillTimeout", "number"],
    ["settingMaxWriteSize", "maxWriteSize", "number"],
    ["settingMaxEditHunks", "maxEditHunks", "number"],
    ["settingReadImageMaxSizeMB", "readImageMaxSizeMB", "number"],
    ["settingBoardQueryLimit", "boardQueryLimit", "number"],
    ["settingBoardSearchLimit", "boardSearchLimit", "number"],
    ["settingSearchSkipDirs", "searchSkipDirs", "list"],
    ["settingSearchContextLines", "searchContextLines", "number"],
    ["settingSearchMaxMatches", "searchMaxMatches", "number"],
    ["settingSearchLineMaxChars", "searchLineMaxChars", "number"],
    ["settingCodeToolsEnabled", "codeToolsEnabled", "bool"],
    ["settingCodeToolsMaxFileSize", "codeToolsMaxFileSize", "number"],
    ["settingCodeOutlineMaxEntries", "codeOutlineMaxEntries", "number"],
    ["settingCodeSearchDefMaxResults", "codeSearchDefMaxResults", "number"],
    ["settingCodeSearchDefMaxBytes", "codeSearchDefMaxBytes", "number"],
    ["settingCodeSearchNodeMaxResults", "codeSearchNodeMaxResults", "number"],
    ["settingCodeToolsDryRunDefault", "codeToolsDryRunDefault", "bool"],
    ["settingCodeEditNodeMaxReplacements",
      "codeEditNodeMaxReplacements", "number"],
    ["settingInterval", "interval", "number"],
    ["settingVerbose", "verbose", "bool"],
    ["settingDuplicateDetectionEnabled",
      "duplicateDetectionEnabled", "bool"],
    ["settingChatSystemPrompt", "chatSystemPrompt", "text"],
    ["settingChatDuplicateDetectionEnabled",
      "chatDuplicateDetectionEnabled", "bool"],
    ["settingChatDuplicateStopAt", "chatDuplicateStopAt", "number"],
    ["settingChatImageMaxSizeMB", "chatImageMaxSizeMB", "number"],
    ["settingLoopPrompt", "loopPrompt", "text"],
  ];

  function setMessage(text, isError) {
    domSetMessage(el.settingsMessage, text, isError ? "error" : undefined);
  }

  // -- skills section ---------------------------------------------------

  // One row per skill: an enable checkbox, the skill name, an origin
  // badge and the description. Disabled skills stay listed (visibly
  // muted) so the user can re-enable them. Rows are rebuilt from
  // scratch on every render, so no per-row state outlives a re-render.
  function renderSkills(entries) {
    const container = el.settingSkills;
    if (!container) return;
    container.innerHTML = "";
    for (const entry of entries) {
      const enabled = entry.enabled !== false;
      const row = document.createElement("div");
      row.className = "skill-row" + (enabled ? "" : " disabled");
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = enabled;
      box.addEventListener("change", () => {
        state.skills[entry.name] = box.checked;
        row.classList.toggle("disabled", !box.checked);
      });
      const name = document.createElement("span");
      name.className = "skill-name";
      name.textContent = entry.name;
      label.appendChild(box);
      label.appendChild(name);
      const origin = document.createElement("span");
      origin.className = "skill-origin";
      origin.textContent = entry.origin || "";
      const description = document.createElement("span");
      description.className = "skill-description";
      description.textContent = entry.description || "";
      row.appendChild(label);
      row.appendChild(origin);
      row.appendChild(description);
      container.appendChild(row);
    }
  }

  // The listing plus any disabled settings entries whose name is not
  // currently resolvable (so those entries survive a save round-trip).
  function mergeSkillEntries(entries) {
    const merged = (entries || []).slice();
    const known = new Set(merged.map((entry) => entry.name));
    for (const [name, flag] of Object.entries(state.skills)) {
      if (!known.has(name)) {
        merged.push({
          name: name,
          description: "",
          origin: "",
          enabled: Boolean(flag),
        });
      }
    }
    return merged;
  }

  function render(settings) {
    state.settings = settings;
    el.settingModel.value = settings.model || "";
    el.settingProvider.value = settings.provider || "openai-compatible";
    el.settingBaseUrl.value = settings.baseUrl || "";
    el.settingMaxIterations.value = String(settings.maxIterations);
    el.settingMaxSteps.value = String(settings.maxSteps);
    el.settingProgressSteps.value = String(settings.progressSteps);
    el.settingProgressPromptLimit.value = String(settings.progressPromptLimit);
    el.settingPromptFiles.value = Array.isArray(settings.promptFiles)
      ? settings.promptFiles.join(", ")
      : "";
    el.settingPromptFileLimit.value = String(settings.promptFileLimit);
    el.settingProjectGuidanceHint.value = settings.projectGuidanceHint || "";
    el.settingCommandTimeout.value = String(settings.commandTimeout);
    el.settingMaxOutput.value = String(settings.maxOutput);
    el.settingMaxTokens.value = String(settings.maxTokens);
    el.settingContextWindow.value = String(settings.contextWindow);
    el.settingCompactAtPercent.value = String(settings.compactAtPercent);
    el.settingCompactSummaryMaxChars.value = String(settings.compactSummaryMaxChars);
    el.settingPollInterval.value = String(settings.pollInterval);
    el.settingKillGraceTimeout.value = String(settings.killGraceTimeout);
    el.settingTaskkillTimeout.value = String(settings.taskkillTimeout);
    el.settingMaxWriteSize.value = String(settings.maxWriteSize);
    el.settingMaxEditHunks.value = String(settings.maxEditHunks);
    el.settingReadImageMaxSizeMB.value = String(settings.readImageMaxSizeMB);
    el.settingBoardQueryLimit.value = String(settings.boardQueryLimit);
    el.settingBoardSearchLimit.value = String(settings.boardSearchLimit);
    el.settingSearchSkipDirs.value = Array.isArray(settings.searchSkipDirs)
      ? settings.searchSkipDirs.join(", ")
      : "";
    el.settingSearchContextLines.value = String(settings.searchContextLines);
    el.settingSearchMaxMatches.value = String(settings.searchMaxMatches);
    el.settingSearchLineMaxChars.value = String(settings.searchLineMaxChars);
    el.settingCodeToolsEnabled.checked = Boolean(settings.codeToolsEnabled);
    el.settingCodeToolsMaxFileSize.value =
      String(settings.codeToolsMaxFileSize);
    el.settingCodeOutlineMaxEntries.value =
      String(settings.codeOutlineMaxEntries);
    el.settingCodeSearchDefMaxResults.value =
      String(settings.codeSearchDefMaxResults);
    el.settingCodeSearchDefMaxBytes.value =
      String(settings.codeSearchDefMaxBytes);
    el.settingCodeSearchNodeMaxResults.value =
      String(settings.codeSearchNodeMaxResults);
    el.settingCodeToolsDryRunDefault.checked =
      Boolean(settings.codeToolsDryRunDefault);
    el.settingCodeEditNodeMaxReplacements.value =
      String(settings.codeEditNodeMaxReplacements);
    el.settingInterval.value = String(settings.interval);
    el.settingVerbose.checked = Boolean(settings.verbose);
    el.settingDuplicateDetectionEnabled.checked =
      Boolean(settings.duplicateDetectionEnabled);
    el.settingChatSystemPrompt.value = settings.chatSystemPrompt || "";
    el.settingChatDuplicateDetectionEnabled.checked =
      Boolean(settings.chatDuplicateDetectionEnabled);
    el.settingChatDuplicateStopAt.value = String(settings.chatDuplicateStopAt);
    el.settingChatImageMaxSizeMB.value = String(settings.chatImageMaxSizeMB);
    el.settingLoopPrompt.value = settings.loopPrompt || "";
    // Seed the skills map from the loaded settings; the rendered rows
    // come from the last /api/skills listing (mergeSkillEntries keeps
    // disabled names that are no longer resolvable).
    state.skills = Object.assign({},
      settings.skills && typeof settings.skills === "object"
        ? settings.skills : {});
    renderSkills(mergeSkillEntries(lastSkillEntries));
    markModified();
  }

  // -- modified markers --------------------------------------------------

  // True when a field's current value differs from the built-in default.
  // Without defaults (not loaded yet) nothing is marked.
  function isFieldModified(spec) {
    const defaults = state.defaults;
    if (!defaults) return false;
    const node = el[spec[0]];
    const def = defaults[spec[1]];
    if (spec[2] === "bool") {
      return Boolean(node.checked) !== Boolean(def);
    }
    const current = node.value.trim();
    if (spec[2] === "list") {
      // Comma-separated list field (search skip dirs): compare the
      // cleaned entries, so whitespace-only edits do not count.
      const clean = (text) => text.split(",")
        .map((entry) => entry.trim())
        .filter((entry) => entry !== "")
        .join(",");
      const def = Array.isArray(defaults[spec[1]])
        ? defaults[spec[1]].join(",") : "";
      return clean(current) !== clean(def);
    }
    if (spec[2] === "number") {
      if (current === "") return true;
      const num = Number(current);
      if (!Number.isFinite(num)) return true;
      return num !== Number(def);
    }
    return current !== String(def === undefined || def === null ? "" : def);
  }

  // Toggles the "modified" class on every field whose value differs from
  // the default.
  function markModified() {
    for (const spec of MODIFIED_FIELD_SPECS) {
      el[spec[0]].classList.toggle("modified", isFieldModified(spec));
    }
  }

  function collect() {
    return {
      model: el.settingModel.value.trim(),
      provider: el.settingProvider.value,
      baseUrl: el.settingBaseUrl.value.trim(),
      maxIterations: Number(el.settingMaxIterations.value),
      maxSteps: Number(el.settingMaxSteps.value),
      progressSteps: Number(el.settingProgressSteps.value),
      progressPromptLimit: Number(el.settingProgressPromptLimit.value),
      promptFiles: el.settingPromptFiles.value
        .split(",")
        .map((entry) => entry.trim())
        .filter((entry) => entry !== ""),
      promptFileLimit: Number(el.settingPromptFileLimit.value),
      projectGuidanceHint: el.settingProjectGuidanceHint.value.trim(),
      commandTimeout: Number(el.settingCommandTimeout.value),
      maxOutput: Number(el.settingMaxOutput.value),
      maxTokens: Number(el.settingMaxTokens.value),
      contextWindow: Number(el.settingContextWindow.value),
      compactAtPercent: Number(el.settingCompactAtPercent.value),
      compactSummaryMaxChars: Number(el.settingCompactSummaryMaxChars.value),
      pollInterval: Number(el.settingPollInterval.value),
      killGraceTimeout: Number(el.settingKillGraceTimeout.value),
      taskkillTimeout: Number(el.settingTaskkillTimeout.value),
      maxWriteSize: Number(el.settingMaxWriteSize.value),
      maxEditHunks: Number(el.settingMaxEditHunks.value),
      readImageMaxSizeMB: Number(el.settingReadImageMaxSizeMB.value),
      boardQueryLimit: Number(el.settingBoardQueryLimit.value),
      boardSearchLimit: Number(el.settingBoardSearchLimit.value),
      searchSkipDirs: el.settingSearchSkipDirs.value
        .split(",")
        .map((entry) => entry.trim())
        .filter((entry) => entry !== ""),
      searchContextLines: Number(el.settingSearchContextLines.value),
      searchMaxMatches: Number(el.settingSearchMaxMatches.value),
      searchLineMaxChars: Number(el.settingSearchLineMaxChars.value),
      codeToolsEnabled: el.settingCodeToolsEnabled.checked,
      codeToolsMaxFileSize: Number(el.settingCodeToolsMaxFileSize.value),
      codeOutlineMaxEntries: Number(el.settingCodeOutlineMaxEntries.value),
      codeSearchDefMaxResults: Number(el.settingCodeSearchDefMaxResults.value),
      codeSearchDefMaxBytes: Number(el.settingCodeSearchDefMaxBytes.value),
      codeSearchNodeMaxResults: Number(el.settingCodeSearchNodeMaxResults.value),
      codeToolsDryRunDefault: el.settingCodeToolsDryRunDefault.checked,
      codeEditNodeMaxReplacements: Number(
        el.settingCodeEditNodeMaxReplacements.value),
      interval: Number(el.settingInterval.value),
      verbose: el.settingVerbose.checked,
      duplicateDetectionEnabled: el.settingDuplicateDetectionEnabled.checked,
      chatSystemPrompt: el.settingChatSystemPrompt.value.trim(),
      chatDuplicateDetectionEnabled:
        el.settingChatDuplicateDetectionEnabled.checked,
      chatDuplicateStopAt: Number(el.settingChatDuplicateStopAt.value),
      chatImageMaxSizeMB: Number(el.settingChatImageMaxSizeMB.value),
      loopPrompt: el.settingLoopPrompt.value.trim(),
      skills: Object.assign({}, state.skills),
    };
  }

  // Client-side validation mirroring the server rules.
  function validate(data) {
    if (data.provider !== "openai-compatible" && data.provider !== "anthropic") {
      return "API provider must be openai-compatible or anthropic.";
    }
    if (!data.baseUrl) return "Base URL must not be empty.";
    if (!/^https?:\/\/.+/.test(data.baseUrl)) {
      return "Base URL must be an http(s) URL.";
    }
    if (!Number.isInteger(data.maxIterations) || data.maxIterations < 1) {
      return "Max iterations must be at least 1.";
    }
    if (!Number.isInteger(data.maxSteps) || data.maxSteps < 1) {
      return "Max steps must be at least 1.";
    }
    if (!Number.isInteger(data.progressSteps) || data.progressSteps < 1) {
      return "Progress steps must be at least 1.";
    }
    if (!Number.isInteger(data.progressPromptLimit) || data.progressPromptLimit < 1000) {
      return "Progress prompt limit must be at least 1000.";
    }
    if (!Array.isArray(data.promptFiles)) {
      return "Prompt files must be a list of workspace-relative paths.";
    }
    for (const entry of data.promptFiles) {
      if (typeof entry !== "string" || !entry.trim()) {
        return "Prompt files must be non-empty strings.";
      }
      if (entry.startsWith("/") || entry.startsWith("\\") || /^[A-Za-z]:/.test(entry)
          || entry.split(/[\\/]/).includes("..")) {
        return "Prompt files must be workspace-relative paths without '..' components.";
      }
    }
    if (!Number.isInteger(data.promptFileLimit) || data.promptFileLimit < 1000) {
      return "Prompt file limit must be at least 1000.";
    }
    if (!Number.isFinite(data.commandTimeout) || data.commandTimeout <= 0) {
      return "Command timeout must be positive.";
    }
    if (!Number.isInteger(data.maxOutput) || data.maxOutput < 500) {
      return "Max output must be at least 500.";
    }
    if (!Number.isInteger(data.maxTokens) || data.maxTokens < 1) {
      return "Max tokens must be at least 1.";
    }
    if (!Number.isInteger(data.contextWindow) || data.contextWindow < 1) {
      return "Context window must be at least 1.";
    }
    if (!Number.isInteger(data.compactAtPercent) || data.compactAtPercent < 1 || data.compactAtPercent > 100) {
      return "Compact at percent must be between 1 and 100.";
    }
    if (!Number.isInteger(data.compactSummaryMaxChars) || data.compactSummaryMaxChars < 1000) {
      return "Compact summary max chars must be at least 1000.";
    }
    if (!Number.isFinite(data.pollInterval) || data.pollInterval <= 0) {
      return "Poll interval must be positive.";
    }
    if (!Number.isFinite(data.killGraceTimeout) || data.killGraceTimeout <= 0) {
      return "Kill grace timeout must be positive.";
    }
    if (!Number.isFinite(data.taskkillTimeout) || data.taskkillTimeout <= 0) {
      return "Taskkill timeout must be positive.";
    }
    if (!Number.isInteger(data.maxWriteSize) || data.maxWriteSize < 1) {
      return "Max write size must be at least 1.";
    }
    if (!Number.isInteger(data.maxEditHunks) || data.maxEditHunks < 1) {
      return "Max edit hunks must be at least 1.";
    }
    if (!Number.isInteger(data.readImageMaxSizeMB)
        || data.readImageMaxSizeMB < 1) {
      return "Max read image size must be at least 1 MB.";
    }
    if (!Number.isInteger(data.boardQueryLimit) || data.boardQueryLimit < 1) {
      return "Board query limit must be at least 1.";
    }
    if (!Number.isInteger(data.boardSearchLimit) || data.boardSearchLimit < 1) {
      return "Board search limit must be at least 1.";
    }
    if (!Array.isArray(data.searchSkipDirs)) {
      return "Search skip dirs must be a list of directory names.";
    }
    for (const dir of data.searchSkipDirs) {
      if (typeof dir !== "string" || !dir.trim()) {
        return "Search skip dirs must be non-empty strings.";
      }
    }
    if (!Number.isInteger(data.searchContextLines) || data.searchContextLines < 0) {
      return "Search context lines must be at least 0.";
    }
    if (!Number.isInteger(data.searchMaxMatches) || data.searchMaxMatches < 1) {
      return "Search max matches must be at least 1.";
    }
    if (!Number.isInteger(data.searchLineMaxChars) || data.searchLineMaxChars < 50) {
      return "Search line max chars must be at least 50.";
    }
    if (!Number.isInteger(data.codeToolsMaxFileSize) || data.codeToolsMaxFileSize < 1) {
      return "Code tools max file size must be at least 1.";
    }
    if (!Number.isInteger(data.codeOutlineMaxEntries) || data.codeOutlineMaxEntries < 1) {
      return "Code outline max entries must be at least 1.";
    }
    if (!Number.isInteger(data.codeSearchDefMaxResults) || data.codeSearchDefMaxResults < 1) {
      return "Code find-def max results must be at least 1.";
    }
    if (!Number.isInteger(data.codeSearchDefMaxBytes) || data.codeSearchDefMaxBytes < 500) {
      return "Code find-def max bytes must be at least 500.";
    }
    if (!Number.isInteger(data.codeSearchNodeMaxResults) || data.codeSearchNodeMaxResults < 1) {
      return "Code find-node max results must be at least 1.";
    }
    if (!Number.isInteger(data.codeEditNodeMaxReplacements) || data.codeEditNodeMaxReplacements < 1) {
      return "Code edit-node max replacements must be at least 1.";
    }
    if (!Number.isFinite(data.interval) || data.interval < 0) {
      return "Interval must be at least 0.";
    }
    if (!Number.isInteger(data.chatDuplicateStopAt) || data.chatDuplicateStopAt < 1) {
      return "Chat duplicate stop threshold must be at least 1.";
    }
    if (!Number.isInteger(data.chatImageMaxSizeMB) || data.chatImageMaxSizeMB < 1) {
      return "Chat image max size must be at least 1 MB.";
    }
    if (!data.loopPrompt) {
      return "Loop prompt must not be empty.";
    }
    if (data.loopPrompt.length > 65536) {
      return "Loop prompt must be at most 65536 characters.";
    }
    return "";
  }

  // The last /api/skills listing, so a re-render (after a save) can
  // rebuild the rows without re-fetching.
  let lastSkillEntries = [];

  async function refresh() {
    try {
      const [data, skillData] = await Promise.all([
        api.settings(),
        api.skills().catch(() => ({ skills: [] })),
      ]);
      state.defaults = data.defaults || null;
      lastSkillEntries = (skillData && skillData.skills) || [];
      render(data.settings);
      setMessage("");
    } catch (err) {
      setMessage(err.message, true);
    }
  }

  async function save() {
    const data = collect();
    const problem = validate(data);
    if (problem) {
      setMessage(problem, true);
      return false;
    }
    try {
      const result = await api.saveSettings(data);
      render(result.settings);
      setMessage("Settings saved. They apply to the next loop.", false);
      return true;
    } catch (err) {
      setMessage(err.message, true);
      return false;
    }
  }

  function reset() {
    if (state.defaults) {
      render(state.defaults);
      setMessage("Defaults loaded. Press Save to apply them.", false);
    }
  }

  // Icons precede their labels (the chat.js innerHTML pattern: the
  // markup is a trusted constant and the .icon guard keeps a re-wire
  // from duplicating the icon).
  function paintButtonIcons() {
    const buttons = [
      [el.btnSaveSettings, icon("check")],
      [el.btnResetSettings, icon("arrow-uturn-left")],
    ];
    for (const [button, markup] of buttons) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = markup + button.innerHTML;
    }
  }

  function wire() {
    paintButtonIcons();
    el.btnSaveSettings.addEventListener("click", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      save();
    });
    el.btnResetSettings.addEventListener("click", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      reset();
    });
    el.settingsForm.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      save();
    });
    // The markers track unsaved edits: re-evaluate on every input/change
    // event in the form (both bubble up from the fields).
    el.settingsForm.addEventListener("input", () => markModified());
    el.settingsForm.addEventListener("change", () => markModified());
  }

  return { refresh, render, save, reset, validate, collect, wire, state };
}

// Registration (registry.js): the settings view loads its data at boot and
// when navigated to. It is never refreshed while it is shown, so edits in
// progress are never overridden; to refresh, navigate away and back.
registerView("settings", createSettingsModule, {
  viewId: "settings-view",
  refresh: (mod) => mod.refresh(),
  onShow: (mod) => mod.refresh(),
});
