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
    settingAnthropicThinkingBudgetLow: byId(
      "setting-anthropic-thinking-budget-low"),
    settingAnthropicThinkingBudgetMedium: byId(
      "setting-anthropic-thinking-budget-medium"),
    settingAnthropicThinkingBudgetHigh: byId(
      "setting-anthropic-thinking-budget-high"),
    settingCompactSummaryMaxChars: byId("setting-compact-summary-max-chars"),
    settingCompactMode: byId("setting-compact-mode"),
    settingDateFormat: byId("setting-date-format"),
    settingPollInterval: byId("setting-poll-interval"),
    settingKillGraceTimeout: byId("setting-kill-grace-timeout"),
    settingTaskkillTimeout: byId("setting-taskkill-timeout"),
    settingMaxWriteSize: byId("setting-max-write-size"),
    settingMaxEditHunks: byId("setting-max-edit-hunks"),
    settingReadImageMaxSizeMB: byId("setting-read-image-max-size-mb"),
    settingBoardQueryLimit: byId("setting-board-query-limit"),
    settingBoardSearchLimit: byId("setting-board-search-limit"),
    settingBoardToolMaxChars: byId("setting-board-tool-max-chars"),
    settingToolPolicyCeilingChars: byId("setting-tool-policy-ceiling-chars"),
    settingToolPolicyCeilingRunCommand: byId(
      "setting-tool-policy-ceiling-run-command"),
    settingToolPolicyCeilingCompact: byId(
      "setting-tool-policy-ceiling-compact"),
    settingToolPolicyProgressReadChars: byId(
      "setting-tool-policy-progress-read-chars"),
    settingSearchSkipDirs: byId("setting-search-skip-dirs"),
    settingSearchContextLines: byId("setting-search-context-lines"),
    settingSearchMaxMatches: byId("setting-search-max-matches"),
    settingSearchLineMaxChars: byId("setting-search-line-max-chars"),
    settingCodeToolsMaxFileSize: byId("setting-code-tools-max-file-size"),
    settingCodeOutlineMaxEntries: byId("setting-code-outline-max-entries"),
    settingCodeSearchDefMaxResults: byId("setting-code-search-def-max-results"),
    settingCodeSearchDefMaxBytes: byId("setting-code-search-def-max-bytes"),
    settingCodeSearchNodeMaxResults: byId("setting-code-search-node-max-results"),
    settingCodeEditNodeMaxReplacements: byId(
      "setting-code-edit-node-max-replacements"),
    settingLoopThinkingLevel: byId("setting-loop-thinking-level"),
    settingChatThinkingLevel: byId("setting-chat-thinking-level"),
    settingSubagentThinkingLevel: byId(
      "setting-subagent-thinking-level"),
    settingInterval: byId("setting-interval"),
    settingVerbose: byId("setting-verbose"),
    settingChatSystemPrompt: byId("setting-chat-system-prompt"),
    settingChatImageMaxSizeMB: byId("setting-chat-image-max-size-mb"),
    settingLoopPrompt: byId("setting-loop-prompt"),
    settingSkillsDir: byId("setting-skills-dir"),
    settingSkills: byId("setting-skills"),
    settingsMessage: byId("settings-message"),
    btnSaveSettings: byId("btn-save-settings"),
    btnResetSettings: byId("btn-reset-settings"),
  };

  const state = {
    settings: null,
    defaults: null,
  };

  // Settings whose baseline must be compared with semantics the field
  // component does not own: "list" fields compare cleaned comma-
  // separated entries, so whitespace-only edits do not count. The
  // component owns the text/number/checkbox comparison. Each entry:
  // [el key, settings key].
  const LIST_BASELINE_SPECS = [
    ["settingPromptFiles", "promptFiles"],
    ["settingSearchSkipDirs", "searchSkipDirs"],
  ];

  // Maps an el key ("settingMaxIterations") to its settings key
  // ("maxIterations"): drop the "setting" prefix, then lower-case the
  // first letter of what remains.
  function settingsKeyFor(elKey) {
    return elKey.slice("setting".length, "setting".length + 1).toLowerCase()
      + elKey.slice("setting".length + 1);
  }

  // A failed save answers on three channels: an error toast (the loud
  // one, always visible), the offending field's own error state, and the
  // inline status line (for narrow windows / keyboard users). Load
  // failures keep the status line alone; action outcomes (saved,
  // defaults loaded) surface as toasts only (toast.js).
  function setMessage(text, isError) {
    domSetMessage(el.settingsMessage, text, isError ? "error" : undefined);
  }

  // The skills section (folder field + Chat/Loop rows) lives in
  // settings-skills.js; the factory owns the per-consumer map state.
  const skills = createSkillsSection({ el });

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
    el.settingAnthropicThinkingBudgetLow.value =
      String(settings.anthropicThinkingBudgetLow);
    el.settingAnthropicThinkingBudgetMedium.value =
      String(settings.anthropicThinkingBudgetMedium);
    el.settingAnthropicThinkingBudgetHigh.value =
      String(settings.anthropicThinkingBudgetHigh);
    el.settingCompactSummaryMaxChars.value = String(settings.compactSummaryMaxChars);
    el.settingCompactMode.value = settings.compactMode || "strip";
    el.settingDateFormat.value = settings.dateFormat || "";
    el.settingPollInterval.value = String(settings.pollInterval);
    el.settingKillGraceTimeout.value = String(settings.killGraceTimeout);
    el.settingTaskkillTimeout.value = String(settings.taskkillTimeout);
    el.settingMaxWriteSize.value = String(settings.maxWriteSize);
    el.settingMaxEditHunks.value = String(settings.maxEditHunks);
    el.settingReadImageMaxSizeMB.value = String(settings.readImageMaxSizeMB);
    el.settingBoardQueryLimit.value = String(settings.boardQueryLimit);
    el.settingBoardSearchLimit.value = String(settings.boardSearchLimit);
    el.settingBoardToolMaxChars.value = String(settings.boardToolMaxChars);
    writeToolPolicyFields(el, readToolPolicy(settings));
    el.settingSearchSkipDirs.value = Array.isArray(settings.searchSkipDirs)
      ? settings.searchSkipDirs.join(", ")
      : "";
    el.settingSearchContextLines.value = String(settings.searchContextLines);
    el.settingSearchMaxMatches.value = String(settings.searchMaxMatches);
    el.settingSearchLineMaxChars.value = String(settings.searchLineMaxChars);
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
    el.settingCodeEditNodeMaxReplacements.value =
      String(settings.codeEditNodeMaxReplacements);
    // Missing stored levels fall back to "auto" (the server default):
    // settings written before the thinking keys existed must not blank
    // the dropdown.
    el.settingLoopThinkingLevel.value = settings.loopThinkingLevel || "auto";
    el.settingChatThinkingLevel.value = settings.chatThinkingLevel || "auto";
    el.settingSubagentThinkingLevel.value =
      settings.subagentThinkingLevel || "auto";
    el.settingInterval.value = String(settings.interval);
    el.settingVerbose.value = Boolean(settings.verbose);
    el.settingChatSystemPrompt.value = settings.chatSystemPrompt || "";
    el.settingChatImageMaxSizeMB.value = String(settings.chatImageMaxSizeMB);
    el.settingLoopPrompt.value = settings.loopPrompt || "";
    el.settingSkillsDir.value = settings.skillsDir || ".skills";
    skills.applyLoaded(settings.skills, lastSkillEntries);
    applyBaselines();
    applyPolicyBaselines();
  }

  // The toolPolicy fields keep their baselines out of the generic
  // applyBaselines() sweep (their el keys do not map to a settings
  // key); the marker state is set explicitly after each render.
  // The baseline is the default block's shape (null = empty field).
  function applyPolicyBaselines() {
    if (!state.defaults) return;
    const baseline = readToolPolicy(state.defaults);
    for (const [elKey, policyKey] of TOOL_POLICY_FIELDS) {
      const field = el[elKey];
      if (!field || typeof field.setBaseline !== "function") continue;
      field.setBaseline(baseline[policyKey]);
    }
  }

  // -- modified markers --------------------------------------------------

  // Cleans a comma-separated list into its comparable form, so
  // whitespace-only edits do not count as modifications.
  function cleanList(entries) {
    return entries
      .split(",")
      .map((entry) => entry.trim())
      .filter((entry) => entry !== "")
      .join(",");
  }

  // Drives every field's modified marker from the built-in defaults:
  // the component evaluates text/number/checkbox itself, so the
  // baseline is just the default value; list fields get their baseline
  // pre-cleaned. Without defaults (not loaded yet) nothing is marked.
  function applyBaselines() {
    const defaults = state.defaults;
    if (!defaults) return;
    for (const key of Object.keys(el)) {
      const field = el[key];
      const settingsKey = settingsKeyFor(key);
      if (field && typeof field.setBaseline === "function"
          && defaults[settingsKey] !== undefined) {
        field.setBaseline(defaults[settingsKey]);
      }
    }
    for (const [key, settingsKey] of LIST_BASELINE_SPECS) {
      const field = el[key];
      const def = defaults[settingsKey];
      field.setBaseline(Array.isArray(def) ? cleanList(def.join(",")) : "");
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
      anthropicThinkingBudgetLow: Number(
        el.settingAnthropicThinkingBudgetLow.value),
      anthropicThinkingBudgetMedium: Number(
        el.settingAnthropicThinkingBudgetMedium.value),
      anthropicThinkingBudgetHigh: Number(
        el.settingAnthropicThinkingBudgetHigh.value),
      compactSummaryMaxChars: Number(el.settingCompactSummaryMaxChars.value),
      compactMode: el.settingCompactMode.value,
      dateFormat: el.settingDateFormat.value,
      pollInterval: Number(el.settingPollInterval.value),
      killGraceTimeout: Number(el.settingKillGraceTimeout.value),
      taskkillTimeout: Number(el.settingTaskkillTimeout.value),
      maxWriteSize: Number(el.settingMaxWriteSize.value),
      maxEditHunks: Number(el.settingMaxEditHunks.value),
      readImageMaxSizeMB: Number(el.settingReadImageMaxSizeMB.value),
      boardQueryLimit: Number(el.settingBoardQueryLimit.value),
      boardSearchLimit: Number(el.settingBoardSearchLimit.value),
      boardToolMaxChars: Number(el.settingBoardToolMaxChars.value),
      toolPolicy: collectToolPolicy(readToolPolicyFields(el)),
      searchSkipDirs: el.settingSearchSkipDirs.value
        .split(",")
        .map((entry) => entry.trim())
        .filter((entry) => entry !== ""),
      searchContextLines: Number(el.settingSearchContextLines.value),
      searchMaxMatches: Number(el.settingSearchMaxMatches.value),
      searchLineMaxChars: Number(el.settingSearchLineMaxChars.value),
      codeToolsMaxFileSize: Number(el.settingCodeToolsMaxFileSize.value),
      codeOutlineMaxEntries: Number(el.settingCodeOutlineMaxEntries.value),
      codeSearchDefMaxResults: Number(el.settingCodeSearchDefMaxResults.value),
      codeSearchDefMaxBytes: Number(el.settingCodeSearchDefMaxBytes.value),
      codeSearchNodeMaxResults: Number(el.settingCodeSearchNodeMaxResults.value),
      codeEditNodeMaxReplacements: Number(
        el.settingCodeEditNodeMaxReplacements.value),
      loopThinkingLevel: el.settingLoopThinkingLevel.value,
      chatThinkingLevel: el.settingChatThinkingLevel.value,
      subagentThinkingLevel: el.settingSubagentThinkingLevel.value,
      interval: Number(el.settingInterval.value),
      verbose: el.settingVerbose.value,
      chatSystemPrompt: el.settingChatSystemPrompt.value.trim(),
      chatImageMaxSizeMB: Number(el.settingChatImageMaxSizeMB.value),
      loopPrompt: el.settingLoopPrompt.value.trim(),
      skillsDir: el.settingSkillsDir.value.trim(),
      skills: skills.collectSkills(),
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

  // Clears every field's error state: a failed save marks only the
  // offending field, but a re-save after fixing a different field must
  // not leave the earlier mark behind.
  function clearFieldErrors() {
    for (const key of Object.keys(el)) {
      const field = el[key];
      if (field && typeof field.clearError === "function") field.clearError();
    }
  }

  // Marks the offending field: its error state carries the message, and
  // the field is scrolled into view and focused so the failure is seen
  // even when the field sits far below the fold (the status line alone
  // is invisible there). A key with no <stylized-field> (none today) or
  // a key with no field falls back to the status line alone.
  function markProblem(problem) {
    clearFieldErrors();
    if (!problem.key) return;
    const field = el["setting" + problem.key.slice(0, 1).toUpperCase()
      + problem.key.slice(1)];
    if (!field || typeof field.setError !== "function") return;
    field.setError(problem.message);
    if (typeof field.scrollIntoView === "function") {
      field.scrollIntoView({ block: "center" });
    }
    if (field.control && typeof field.control.focus === "function") {
      field.control.focus();
    }
  }

  async function save() {
    const data = collect();
    // The toolPolicy block validates ahead of the flat rules: its
    // keys have no single <stylized-field> (four fields feed one
    // nested block), so a failure marks no field — the toast and the
    // status line are the channels.
    const policyProblem = findToolPolicyProblem(readToolPolicyFields(el));
    const problem = policyProblem || findSettingsProblem(data);
    if (problem) {
      toast(problem.message, "error");
      setMessage(problem.message, true);
      markProblem(problem);
      return false;
    }
    try {
      const result = await api.saveSettings(data);
      render(result.settings);
      clearFieldErrors();
      // Clear the inline line: a previous validation problem must not
      // linger next to the success toast (the outcome itself is the toast).
      setMessage("");
      toast("Settings saved. They apply to the next loop.", "success");
      // Apply client-facing config live in this tab: refetch the
      // canonical settings and run the same seam the page-injection
      // script uses (setAppConfig). The refetch — not the POST response
      // body — is deliberate: there is exactly ONE apply path,
      // refetch -> apply. Already-rendered date text is NOT force-
      // re-rendered: formatDate reads the config at render time, so it
      // changes on each view's next natural re-render. Best-effort: a
      // failed refetch leaves the current config untouched.
      try {
        const fresh = await api.settings();
        setAppConfig(appConfigFromSettings(fresh.settings));
      } catch (err) {
        logClientError("settings save: live-config refetch failed", err);
      }
      return true;
    } catch (err) {
      toast(err.message, "error");
      return false;
    }
  }

  function reset() {
    if (state.defaults) {
      render(state.defaults);
      setMessage("");
      toast("Defaults loaded. Press Save to apply them.", "info");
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
    // The top-edge fade (css/forms.css) only paints while content is
    // scrolled above the viewport: toggle data-scrolled on the scroll
    // region from its scroll position.
    const scroll = el.settingsForm.parentNode;
    if (scroll) {
      const syncScrolled = () => {
        scroll.dataset.scrolled = scroll.scrollTop > 0 ? "true" : "false";
      };
      scroll.addEventListener("scroll", syncScrolled);
      syncScrolled();
    }
    // The markers are owned by the fields themselves: each <stylized-
    // field> re-evaluates its baseline on its control's input/change.
  }

  // validate comes from settings-validation.js (validateSettings); the
  // public surface keeps the local name.
  return { refresh, render, save, reset,
           validate: validateSettings, collect, wire, state,
           skills };
}

// Registration (registry.js): the settings view loads its data at boot and
// when navigated to. It is never refreshed while it is shown, so edits in
// progress are never overridden; to refresh, navigate away and back.
registerView("settings", createSettingsModule, {
  viewId: "settings-view",
  refresh: (mod) => mod.refresh(),
  onShow: (mod) => mod.refresh(),
});
