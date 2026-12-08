"use strict";

// Feeder panel: start/stop control, status badge and live log tail.

function createFeederModule(deps) {
  const { api, el } = deps;

  const state = {
    logOffset: 0,
  };

  async function refreshStatus() {
    try {
      const data = await api.feederStatus();
      el.feederStatus.textContent = data.running ? "Feeder running" : "Feeder stopped";
      el.feederStatus.classList.toggle("running", data.running);
      el.feederStatus.classList.toggle("stopped", !data.running);
      el.feederStatus.dataset.status = data.running ? "running" : "stopped";
    } catch (err) {
      el.feederStatus.textContent = "Status unavailable";
      el.feederStatus.dataset.status = "unknown";
    }
  }

  async function start() {
    try {
      const data = await api.startFeeder();
      await refreshStatus();
      appendLog(data.message + "\n");
    } catch (err) {
      appendLog(err.message + "\n");
    }
  }

  async function stop() {
    try {
      const data = await api.stopFeeder();
      await refreshStatus();
      appendLog(data.message + "\n");
    } catch (err) {
      appendLog(err.message + "\n");
    }
  }

  async function pollLog() {
    try {
      const data = await api.feederLog(state.logOffset);
      state.logOffset = data.offset;
      if (data.text) appendLog(data.text);
    } catch (err) {
      // ignore transient log polling errors
    }
  }

  function appendLog(text) {
    el.logOutput.textContent += text;
    el.logOutput.scrollTop = el.logOutput.scrollHeight;
  }

  async function clearLog() {
    try {
      await api.clearFeederLog();
    } catch (err) {
      // fall through: still clear the local view
    }
    el.logOutput.textContent = "";
    state.logOffset = 0;
  }

  function wire() {
    document.getElementById("btn-start").addEventListener("click", start);
    document.getElementById("btn-stop").addEventListener("click", stop);
    document.getElementById("btn-clear-log").addEventListener("click", clearLog);
  }

  return { refreshStatus, start, stop, pollLog, appendLog, clearLog, wire, state };
}
