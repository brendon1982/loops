"use strict";

// Feeder panel: start/stop control, status badge and live log tail.

function createFeederModule(deps) {
  const { api } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    feederStatus: byId("feeder-status"),
    logOutput: byId("log-output"),
  };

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

  // Distance (px) from the bottom that still counts as "at the bottom",
  // mirroring the chat view's stick-to-bottom rule.
  const BOTTOM_THRESHOLD = 40;

  function appendLog(text) {
    const node = el.logOutput;
    // Stick-to-bottom: only follow new log lines when the user is already
    // at (or near) the bottom, so scrolling up to read history is not
    // interrupted by the log tail.
    const atBottom = node.scrollHeight - node.scrollTop - node.clientHeight
      <= BOTTOM_THRESHOLD;
    node.textContent += text;
    if (atBottom) node.scrollTop = node.scrollHeight;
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
    byId("btn-start").addEventListener("click", start);
    byId("btn-stop").addEventListener("click", stop);
    byId("btn-clear-log").addEventListener("click", clearLog);
  }

  return { refreshStatus, start, stop, pollLog, appendLog, clearLog, wire, state };
}

// Registration (registry.js): the feeder status refreshes every 3s and the
// log tail polls every 2s, both unconditionally (the feeder view is not
// always the active one).
registerView("feeder", createFeederModule, {
  viewId: "feeder-view",
  refresh: (mod) => { mod.refreshStatus(); mod.pollLog(); },
  intervals: [
    { ms: 3000, run: (mod) => mod.refreshStatus() },
    { ms: 2000, run: (mod) => mod.pollLog() },
  ],
});
