"use strict";

// Settings view: loads the loop settings from the server, renders them in
// a form, validates client-side (same rules as the server) and saves them.
// Changes apply to the next loop: the feeder re-reads settings.json before
// every loop it starts.

function createSettingsModule(deps) {
  const { api, el } = deps;
  // The settings module creates pipeline-editor rows dynamically; use
  // the injected document when present, falling back to the global one.
  const elDocument = deps.document ||
    (typeof document !== "undefined" ? document : null);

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

  function setMessage(text, isError) {
    el.settingsMessage.textContent = text;
    el.settingsMessage.classList.toggle("error", Boolean(isError));
  }

  function render(settings) {
    state.settings = settings;
    el.settingModel.value = settings.model || "";
    el.settingBaseUrl.value = settings.baseUrl || "";
    el.settingMaxIterations.value = String(settings.maxIterations);
    el.settingMaxSteps.value = String(settings.maxSteps);
    el.settingProgressSteps.value = String(settings.progressSteps);
    el.settingProgressPromptLimit.value = String(settings.progressPromptLimit);
    el.settingCommandTimeout.value = String(settings.commandTimeout);
    el.settingMaxOutput.value = String(settings.maxOutput);
    el.settingMaxTokens.value = String(settings.maxTokens);
    el.settingPollInterval.value = String(settings.pollInterval);
    el.settingKillGraceTimeout.value = String(settings.killGraceTimeout);
    el.settingTaskkillTimeout.value = String(settings.taskkillTimeout);
    el.settingMaxWriteSize.value = String(settings.maxWriteSize);
    el.settingMaxEditHunks.value = String(settings.maxEditHunks);
    el.settingBoardQueryLimit.value = String(settings.boardQueryLimit);
    el.settingBoardSearchLimit.value = String(settings.boardSearchLimit);
    el.settingInterval.value = String(settings.interval);
    el.settingVerbose.checked = Boolean(settings.verbose);
    el.settingChatSystemPrompt.value = settings.chatSystemPrompt || "";
    el.settingChatDuplicateStopAt.value = String(settings.chatDuplicateStopAt);
    el.settingLoopPrompt.value = settings.loopPrompt || "";
    el.settingMaxPipelineRounds.value = String(settings.maxPipelineRounds);
    state.pipeline = Array.isArray(settings.reviewPipeline)
      ? settings.reviewPipeline.map((step) => Object.assign({}, step))
      : [];
    renderPipeline();
  }

  // -- review pipeline editor -------------------------------------------

  function renderPipeline() {
    el.pipelineSteps.textContent = "";
    state.pipeline.forEach((step, index) => {
      el.pipelineSteps.appendChild(buildPipelineRow(step, index));
    });
  }

  function buildPipelineRow(step, index) {
    const row = elDocument.createElement("div");
    row.className = "pipeline-step";

    const nameInput = elDocument.createElement("input");
    nameInput.type = "text";
    nameInput.className = "pipeline-step-name";
    nameInput.value = step.name || "";
    nameInput.addEventListener("input", () => {
      state.pipeline[index].name = nameInput.value;
    });

    const promptInput = elDocument.createElement("textarea");
    promptInput.rows = 3;
    promptInput.className = "pipeline-step-prompt";
    promptInput.value = step.systemPrompt || "";
    promptInput.addEventListener("input", () => {
      state.pipeline[index].systemPrompt = promptInput.value;
    });

    const modelInput = elDocument.createElement("input");
    modelInput.type = "text";
    modelInput.className = "pipeline-step-model";
    modelInput.placeholder = "(empty = default model)";
    modelInput.value = step.model || "";
    modelInput.addEventListener("input", () => {
      state.pipeline[index].model = modelInput.value;
    });

    const capsInputs = {};
    for (const field of PIPELINE_STEP_INT_FIELDS) {
      const input = elDocument.createElement("input");
      input.type = "number";
      input.min = "1";
      input.className = "pipeline-step-" + field.toLowerCase();
      input.value = step[field] === undefined ? "" : String(step[field]);
      input.addEventListener("input", () => {
        const raw = input.value.trim();
        if (raw === "") {
          delete state.pipeline[index][field];
        } else {
          state.pipeline[index][field] = Number(raw);
        }
      });
      capsInputs[field] = input;
    }

    const upButton = elDocument.createElement("button");
    upButton.type = "button";
    upButton.className = "pipeline-step-up";
    upButton.textContent = "Up";
    upButton.disabled = index === 0;
    upButton.addEventListener("click", () => moveStep(index, -1));

    const downButton = elDocument.createElement("button");
    downButton.type = "button";
    downButton.className = "pipeline-step-down";
    downButton.textContent = "Down";
    downButton.disabled = index === state.pipeline.length - 1;
    downButton.addEventListener("click", () => moveStep(index, 1));

    const removeButton = elDocument.createElement("button");
    removeButton.type = "button";
    removeButton.className = "pipeline-step-remove";
    removeButton.textContent = "Remove";
    removeButton.addEventListener("click", () => removeStep(index));

    row.appendChild(nameInput);
    row.appendChild(promptInput);
    row.appendChild(modelInput);
    for (const field of PIPELINE_STEP_INT_FIELDS) {
      row.appendChild(capsInputs[field]);
    }
    row.appendChild(upButton);
    row.appendChild(downButton);
    row.appendChild(removeButton);
    return row;
  }

  function moveStep(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= state.pipeline.length) return;
    const steps = state.pipeline;
    const moved = steps.splice(index, 1)[0];
    steps.splice(target, 0, moved);
    renderPipeline();
  }

  function removeStep(index) {
    state.pipeline.splice(index, 1);
    renderPipeline();
  }

  function addStep() {
    state.pipeline.push({ name: "", systemPrompt: "", model: "" });
    renderPipeline();
  }

  function collect() {
    return {
      model: el.settingModel.value.trim(),
      baseUrl: el.settingBaseUrl.value.trim(),
      maxIterations: Number(el.settingMaxIterations.value),
      maxSteps: Number(el.settingMaxSteps.value),
      progressSteps: Number(el.settingProgressSteps.value),
      progressPromptLimit: Number(el.settingProgressPromptLimit.value),
      commandTimeout: Number(el.settingCommandTimeout.value),
      maxOutput: Number(el.settingMaxOutput.value),
      maxTokens: Number(el.settingMaxTokens.value),
      pollInterval: Number(el.settingPollInterval.value),
      killGraceTimeout: Number(el.settingKillGraceTimeout.value),
      taskkillTimeout: Number(el.settingTaskkillTimeout.value),
      maxWriteSize: Number(el.settingMaxWriteSize.value),
      maxEditHunks: Number(el.settingMaxEditHunks.value),
      boardQueryLimit: Number(el.settingBoardQueryLimit.value),
      boardSearchLimit: Number(el.settingBoardSearchLimit.value),
      interval: Number(el.settingInterval.value),
      verbose: el.settingVerbose.checked,
      chatSystemPrompt: el.settingChatSystemPrompt.value.trim(),
      chatDuplicateStopAt: Number(el.settingChatDuplicateStopAt.value),
      loopPrompt: el.settingLoopPrompt.value.trim(),
      maxPipelineRounds: Number(el.settingMaxPipelineRounds.value),
      reviewPipeline: state.pipeline.map((step) => {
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
    if (!Number.isFinite(data.commandTimeout) || data.commandTimeout <= 0) {
      return "Command timeout must be positive.";
    }
    if (!Number.isInteger(data.maxOutput) || data.maxOutput < 500) {
      return "Max output must be at least 500.";
    }
    if (!Number.isInteger(data.maxTokens) || data.maxTokens < 1) {
      return "Max tokens must be at least 1.";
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
    if (!Number.isInteger(data.boardQueryLimit) || data.boardQueryLimit < 1) {
      return "Board query limit must be at least 1.";
    }
    if (!Number.isInteger(data.boardSearchLimit) || data.boardSearchLimit < 1) {
      return "Board search limit must be at least 1.";
    }
    if (!Number.isFinite(data.interval) || data.interval < 0) {
      return "Interval must be at least 0.";
    }
    if (!Number.isInteger(data.chatDuplicateStopAt) || data.chatDuplicateStopAt < 1) {
      return "Chat duplicate stop threshold must be at least 1.";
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
  }

  return { refresh, render, save, reset, validate, collect, wire, state };
}
