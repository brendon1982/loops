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
    const problem = validateSettings(data);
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

  // validate comes from settings-validation.js (validateSettings); the
  // public surface keeps the local name.
  return { refresh, render, save, reset,
           validate: validateSettings, collect, wire, state };
}

// Registration (registry.js): the settings view loads its data at boot and
// when navigated to. It is never refreshed while it is shown, so edits in
// progress are never overridden; to refresh, navigate away and back.
registerView("settings", createSettingsModule, {
  viewId: "settings-view",
  refresh: (mod) => mod.refresh(),
  onShow: (mod) => mod.refresh(),
});
