"use strict";

// Settings view: loads the loop settings from the server, renders them in
// a form, validates client-side (same rules as the server) and saves them.
// Changes apply to the next loop: the feeder re-reads settings.json before
// every loop it starts.

function createSettingsModule(deps) {
  const { api, el } = deps;

  const state = {
    settings: null,
    defaults: null,
  };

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
  }

  function collect() {
    return {
      model: el.settingModel.value.trim(),
      baseUrl: el.settingBaseUrl.value.trim(),
      maxIterations: Number(el.settingMaxIterations.value),
      maxSteps: Number(el.settingMaxSteps.value),
      progressSteps: Number(el.settingProgressSteps.value),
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
  }

  return { refresh, render, save, reset, validate, collect, wire, state };
}
