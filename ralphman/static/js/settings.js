"use strict";

// Settings view: loads the loop settings from the server, renders them in
// a form, validates client-side (same rules as the server) and saves them.
// Changes apply to the next loop: the feeder re-reads settings.json before
// every loop it starts.

function createSettingsModule(deps) {
  const { api } = deps;
  // The settings module creates pipeline-editor rows dynamically; use
  // the injected document when present, falling back to the global one.
  const elDocument = deps.document ||
    (typeof document !== "undefined" ? document : null);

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
    settingChatSystemPrompt: byId("setting-chat-system-prompt"),
    settingChatDuplicateStopAt: byId("setting-chat-duplicate-stop-at"),
    settingChatImageMaxSizeMB: byId("setting-chat-image-max-size-mb"),
    settingLoopPrompt: byId("setting-loop-prompt"),
    settingMaxPipelineRounds: byId("setting-max-pipeline-rounds"),
    pipelineSteps: byId("pipeline-steps"),
    pipelineModifiedDot: byId("pipeline-modified-dot"),
    btnAddPipelineStep: byId("btn-add-pipeline-step"),
    settingsMessage: byId("settings-message"),
    btnSaveSettings: byId("btn-save-settings"),
    btnResetSettings: byId("btn-reset-settings"),
  };

  const state = {
    settings: null,
    defaults: null,
    // The review pipeline being edited: an array of step objects
    // ({name, systemPrompt, model, maxIterations, maxSteps}). The DOM
    // rows in #pipeline-steps mirror this array one-to-one.
    pipeline: [],
  };

  // Per-step integer caps (mirrors ralphman/settings.py).
  const PIPELINE_STEP_INT_FIELDS = ["maxIterations", "maxSteps"];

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
    ["settingChatSystemPrompt", "chatSystemPrompt", "text"],
    ["settingChatDuplicateStopAt", "chatDuplicateStopAt", "number"],
    ["settingChatImageMaxSizeMB", "chatImageMaxSizeMB", "number"],
    ["settingLoopPrompt", "loopPrompt", "text"],
    ["settingMaxPipelineRounds", "maxPipelineRounds", "number"],
  ];

  function setMessage(text, isError) {
    domSetMessage(el.settingsMessage, text, isError ? "error" : undefined);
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
    el.settingChatSystemPrompt.value = settings.chatSystemPrompt || "";
    el.settingChatDuplicateStopAt.value = String(settings.chatDuplicateStopAt);
    el.settingChatImageMaxSizeMB.value = String(settings.chatImageMaxSizeMB);
    el.settingLoopPrompt.value = settings.loopPrompt || "";
    el.settingMaxPipelineRounds.value = String(settings.maxPipelineRounds);
    state.pipeline = Array.isArray(settings.reviewPipeline)
      ? settings.reviewPipeline.map((step) => Object.assign({}, step))
      : [];
    // Every step gets a stable client-side id: the keyed render uses it
    // as the row key, so rows survive add/remove/reorder re-renders.
    for (const step of state.pipeline) {
      if (step._key === undefined) step._key = nextStepKey();
    }
    renderPipeline();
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

  // The pipeline is marked as a whole: the step list differs from the
  // default pipeline when the cleaned step objects differ (same cleaning
  // as collect(), so whitespace-only edits do not count).
  function pipelineModified() {
    const defaults = state.defaults;
    if (!defaults) return false;
    const clean = (steps) => JSON.stringify((steps || []).map((step) => {
      const c = {
        name: (step.name || "").trim(),
        systemPrompt: (step.systemPrompt || "").trim(),
        model: (step.model || "").trim(),
      };
      for (const field of PIPELINE_STEP_INT_FIELDS) {
        if (step[field] !== undefined) c[field] = step[field];
      }
      return c;
    }));
    return clean(state.pipeline) !== clean(defaults.reviewPipeline);
  }

  // Toggles the "modified" class on every field whose value differs from
  // the default, and on the pipeline container when the step list does.
  function markModified() {
    for (const spec of MODIFIED_FIELD_SPECS) {
      el[spec[0]].classList.toggle("modified", isFieldModified(spec));
    }
    const pipelineDiffers = pipelineModified();
    el.pipelineSteps.classList.toggle("modified", pipelineDiffers);
    if (el.pipelineModifiedDot) {
      setHidden(el.pipelineModifiedDot, !pipelineDiffers);
    }
  }

  // -- review pipeline editor -------------------------------------------

  // Stable keys for pipeline rows. The ids never leave the client
  // (collect() strips them), so a simple counter is enough.
  let stepKeyCounter = 0;
  function nextStepKey() {
    stepKeyCounter += 1;
    return "step-" + stepKeyCounter;
  }

  // Keyed rendering (dom.js renderList): the rows are reconciled by the
  // step's stable _key, so add/remove/reorder re-renders reuse the
  // existing row nodes instead of rebuilding them.
  function renderPipeline() {
    renderList(el.pipelineSteps, state.pipeline, (step) => step._key,
      (step) => buildPipelineRow(step));
  }

  // One pipeline row: the step's inputs plus the Up/Down/Remove buttons.
  // Built once per step key; later renders call `update` to mutate the
  // node in place. The handlers read the step's current index from its
  // dataset, so a reused row keeps working after reorder/remove.
  function buildPipelineRow(step) {
    const row = elDocument.createElement("div");
    row.className = "pipeline-step";
    row.dataset.stepKey = step._key;

    const nameInput = elDocument.createElement("input");
    nameInput.type = "text";
    nameInput.className = "pipeline-step-name";
    nameInput.placeholder = "Name";
    nameInput.setAttribute("aria-label", "Step name");
    nameInput.addEventListener("input", () => {
      step.name = nameInput.value;
    });

    const promptInput = elDocument.createElement("textarea");
    promptInput.rows = 3;
    promptInput.className = "pipeline-step-prompt";
    promptInput.placeholder = "System prompt";
    promptInput.setAttribute("aria-label", "System prompt");
    promptInput.addEventListener("input", () => {
      step.systemPrompt = promptInput.value;
    });

    const modelInput = elDocument.createElement("input");
    modelInput.type = "text";
    modelInput.className = "pipeline-step-model";
    modelInput.placeholder = "(empty = default model)";
    modelInput.setAttribute("aria-label", "Model");
    modelInput.addEventListener("input", () => {
      step.model = modelInput.value;
    });

    const capsInputs = {};
    for (const field of PIPELINE_STEP_INT_FIELDS) {
      const input = elDocument.createElement("input");
      input.type = "number";
      input.min = "1";
      input.className = "pipeline-step-" + field.toLowerCase();
      input.setAttribute("aria-label",
        field === "maxIterations" ? "Max iterations" : "Max steps");
      input.addEventListener("input", () => {
        const raw = input.value.trim();
        if (raw === "") {
          delete step[field];
        } else {
          step[field] = Number(raw);
        }
      });
      capsInputs[field] = input;
    }

    const upButton = elDocument.createElement("button");
    upButton.type = "button";
    upButton.className = "pipeline-step-up";
    upButton.textContent = "Up";
    upButton.setAttribute("aria-label", "Move step up");
    upButton.addEventListener("click", () => moveStep(stepIndex(row), -1));

    const downButton = elDocument.createElement("button");
    downButton.type = "button";
    downButton.className = "pipeline-step-down";
    downButton.textContent = "Down";
    downButton.setAttribute("aria-label", "Move step down");
    downButton.addEventListener("click", () => moveStep(stepIndex(row), 1));

    const removeButton = elDocument.createElement("button");
    removeButton.type = "button";
    removeButton.className = "pipeline-step-remove";
    removeButton.textContent = "Remove";
    removeButton.setAttribute("aria-label", "Remove step");
    removeButton.addEventListener("click", () => removeStep(stepIndex(row)));

    row.appendChild(nameInput);
    row.appendChild(promptInput);
    row.appendChild(modelInput);
    for (const field of PIPELINE_STEP_INT_FIELDS) {
      row.appendChild(capsInputs[field]);
    }
    row.appendChild(upButton);
    row.appendChild(downButton);
    row.appendChild(removeButton);

    function update(next) {
      // The input values mirror the step object, which the input
      // handlers keep in sync with the user's edits, so writing them
      // back is idempotent and never clobbers an in-progress edit.
      nameInput.value = next.name || "";
      promptInput.value = next.systemPrompt || "";
      modelInput.value = next.model || "";
      for (const field of PIPELINE_STEP_INT_FIELDS) {
        capsInputs[field].value =
          next[field] === undefined ? "" : String(next[field]);
      }
      const index = stepIndex(row);
      upButton.disabled = index === 0;
      downButton.disabled = index === state.pipeline.length - 1;
    }

    update(step);
    return { key: step._key, node: row, update };
  }

  // The step object a row currently represents: the row's key is stable,
  // the index in state.pipeline is not (reorder/remove move it).
  function stepIndex(row) {
    return state.pipeline.findIndex((s) => s._key === row.dataset.stepKey);
  }

  function moveStep(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= state.pipeline.length) return;
    const steps = state.pipeline;
    const moved = steps.splice(index, 1)[0];
    steps.splice(target, 0, moved);
    renderPipeline();
    markModified();
  }

  function removeStep(index) {
    state.pipeline.splice(index, 1);
    renderPipeline();
    markModified();
  }

  function addStep() {
    state.pipeline.push({ name: "", systemPrompt: "", model: "",
      _key: nextStepKey() });
    renderPipeline();
    markModified();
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
      chatSystemPrompt: el.settingChatSystemPrompt.value.trim(),
      chatDuplicateStopAt: Number(el.settingChatDuplicateStopAt.value),
      chatImageMaxSizeMB: Number(el.settingChatImageMaxSizeMB.value),
      loopPrompt: el.settingLoopPrompt.value.trim(),
      maxPipelineRounds: Number(el.settingMaxPipelineRounds.value),
      reviewPipeline: state.pipeline.map((step) => {
        // The client-side row key never leaves the client.
        const clean = {
          name: (step.name || "").trim(),
          systemPrompt: (step.systemPrompt || "").trim(),
          model: (step.model || "").trim(),
        };
        for (const field of PIPELINE_STEP_INT_FIELDS) {
          if (step[field] !== undefined) clean[field] = step[field];
        }
        return clean;
      }),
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
    if (!Number.isInteger(data.maxPipelineRounds) || data.maxPipelineRounds < 1) {
      return "Max pipeline rounds must be at least 1.";
    }
    if (!Array.isArray(data.reviewPipeline)) {
      return "Review pipeline must be a list of steps.";
    }
    for (let i = 0; i < data.reviewPipeline.length; i += 1) {
      const step = data.reviewPipeline[i];
      const where = "Review pipeline step " + (i + 1);
      if (!step.name) {
        return where + " must have a name.";
      }
      if (!step.systemPrompt) {
        return where + " (" + step.name + ") must have a system prompt.";
      }
      for (const field of PIPELINE_STEP_INT_FIELDS) {
        if (step[field] === undefined) continue;
        if (!Number.isInteger(step[field]) || step[field] < 1) {
          return where + " (" + step.name + "): " + field +
            " must be at least 1.";
        }
      }
    }
    return "";
  }

  async function refresh() {
    try {
      const data = await api.settings();
      state.defaults = data.defaults || null;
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

  function wire() {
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
    el.btnAddPipelineStep.addEventListener("click", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      addStep();
    });
    // The markers track unsaved edits: re-evaluate on every input/change
    // event in the form (both bubble up from the fields and the
    // dynamically created pipeline rows).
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
