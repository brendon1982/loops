"use strict";

// RalphMan application entry point.
// Wires the DOM elements to the goals, feeder, runs and nav modules.

(function bootstrap() {
  const el = {
    // goals
    goalList: document.getElementById("goal-list"),
    editorPanel: document.getElementById("editor-panel"),
    editorTitle: document.getElementById("editor-title"),
    goalName: document.getElementById("goal-name"),
    goalContent: document.getElementById("goal-content"),
    editorMessage: document.getElementById("editor-message"),
    // feeder
    feederStatus: document.getElementById("feeder-status"),
    logOutput: document.getElementById("log-output"),
    // runs
    runList: document.getElementById("run-list"),
    runDetail: document.getElementById("run-detail"),
    runTitle: document.getElementById("run-title"),
    runConfig: document.getElementById("run-config"),
    iterationList: document.getElementById("iteration-list"),
    iterationDetail: document.getElementById("iteration-detail"),
    iterationTitle: document.getElementById("iteration-title"),
    iterationEvents: document.getElementById("iteration-events"),
    eventFilter: document.getElementById("event-filter"),
    eventFilterCount: document.getElementById("event-filter-count"),
    systemPrompt: document.getElementById("system-prompt"),
    // nav
    views: {
      goals: document.getElementById("goals-view"),
      feeder: document.getElementById("feeder-view"),
      logs: document.getElementById("logs-view"),
    },
    navButtons: Array.from(document.querySelectorAll("nav.side-nav button")),
  };

  const deps = { api, el };

  const nav = createNavModule(deps);
  const goals = createGoalsModule(deps);
  const feeder = createFeederModule(deps);
  const runs = createRunsModule(deps);

  nav.wire();
  goals.wire();
  feeder.wire();
  runs.wire();
  nav.show("goals");

  goals.refresh();
  feeder.refreshStatus();
  feeder.pollLog();
  runs.refresh();

  setInterval(goals.refresh, 5000);
  setInterval(feeder.refreshStatus, 3000);
  setInterval(feeder.pollLog, 2000);
  setInterval(() => {
    if (nav.active() === "logs") runs.refresh();
  }, 10000);
})();
