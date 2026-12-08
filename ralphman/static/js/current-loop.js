"use strict";

// Current Loop view: shows the contents of GOAL.md and PROGRESS.md with a
// refresh button and the loop's running state.

function createCurrentLoopModule(deps) {
  const { api, el } = deps;

  const state = {
    goal: null,
    progress: null,
    loopRunning: false,
  };

  function setMessage(text, isError) {
    el.currentLoopMessage.textContent = text;
    el.currentLoopMessage.classList.toggle("error", Boolean(isError));
  }

  function renderFile(pre, title, data, label) {
    if (!data) {
      pre.textContent = "";
      title.textContent = label;
      return;
    }
    title.textContent = label + " (" + data.name + ")";
    if (data.missing) {
      pre.textContent = "No " + label.toLowerCase() + " file found.";
      return;
    }
    if (data.error) {
      pre.textContent = data.error;
      return;
    }
    pre.textContent = data.content;
  }

  function render() {
    renderFile(el.currentLoopGoal, el.currentLoopGoalTitle, state.goal, "Goal");
    renderFile(el.currentLoopProgress, el.currentLoopProgressTitle,
      state.progress, "Progress");
    el.currentLoopStatus.textContent =
      state.loopRunning ? "Loop running" : "Loop stopped";
    el.currentLoopStatus.classList.toggle("running", state.loopRunning);
    el.currentLoopStatus.classList.toggle("stopped", !state.loopRunning);
    el.currentLoopStatus.dataset.status = state.loopRunning ? "running" : "stopped";
  }

  async function refresh() {
    try {
      const data = await api.currentLoop();
      state.goal = data.goal;
      state.progress = data.progress;
      state.loopRunning = Boolean(data.loopRunning);
      render();
      setMessage("");
    } catch (err) {
      setMessage(err.message, true);
    }
  }

  function wire() {
    el.btnRefreshCurrentLoop.addEventListener("click", refresh);
  }

  return { refresh, render, wire, state };
}
