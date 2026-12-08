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
    // chat
    chatList: document.getElementById("chat-list"),
    chatEmpty: document.getElementById("chat-empty"),
    chatThread: document.getElementById("chat-thread"),
    chatTitle: document.getElementById("chat-title"),
    chatMessages: document.getElementById("chat-messages"),
    chatInput: document.getElementById("chat-input"),
    chatMessage: document.getElementById("chat-message"),
    btnSendChat: document.getElementById("btn-send-chat"),
    btnStopChat: document.getElementById("btn-stop-chat"),
    // confirm dialogue
    confirmOverlay: document.getElementById("confirm-overlay"),
    confirmMessage: document.getElementById("confirm-message"),
    confirmOk: document.getElementById("confirm-ok"),
    confirmCancel: document.getElementById("confirm-cancel"),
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
    // current loop
    currentLoopGoal: document.getElementById("current-loop-goal"),
    currentLoopGoalTitle: document.getElementById("current-loop-goal-title"),
    currentLoopProgress: document.getElementById("current-loop-progress"),
    currentLoopProgressTitle: document.getElementById("current-loop-progress-title"),
    currentLoopStatus: document.getElementById("current-loop-status"),
    currentLoopMessage: document.getElementById("current-loop-message"),
    btnRefreshCurrentLoop: document.getElementById("btn-refresh-current-loop"),
    // settings
    settingsForm: document.getElementById("settings-form"),
    settingModel: document.getElementById("setting-model"),
    settingBaseUrl: document.getElementById("setting-base-url"),
    settingMaxIterations: document.getElementById("setting-max-iterations"),
    settingMaxSteps: document.getElementById("setting-max-steps"),
    settingProgressSteps: document.getElementById("setting-progress-steps"),
    settingCommandTimeout: document.getElementById("setting-command-timeout"),
    settingMaxOutput: document.getElementById("setting-max-output"),
    settingInterval: document.getElementById("setting-interval"),
    settingVerbose: document.getElementById("setting-verbose"),
    settingChatSystemPrompt: document.getElementById("setting-chat-system-prompt"),
    settingChatDuplicateStopAt: document.getElementById("setting-chat-duplicate-stop-at"),
    settingsMessage: document.getElementById("settings-message"),
    btnSaveSettings: document.getElementById("btn-save-settings"),
    btnResetSettings: document.getElementById("btn-reset-settings"),
    // nav
    views: {
      goals: document.getElementById("goals-view"),
      chat: document.getElementById("chat-view"),
      feeder: document.getElementById("feeder-view"),
      "current-loop": document.getElementById("current-loop-view"),
      settings: document.getElementById("settings-view"),
      logs: document.getElementById("logs-view"),
    },
    navButtons: Array.from(document.querySelectorAll("nav.side-nav button")),
  };

  const confirmDialogue = createConfirmModule({ el });

  // The single Server-Sent Events stream shared by every view. It is
  // attached to the selected chat by the chat module and closed when the
  // page is hidden (tab close / navigation away).
  const stream = createEventStream({ api });

  const deps = { api, el, confirm: confirmDialogue.ask, stream };

  const goals = createGoalsModule(deps);
  const chat = createChatModule(deps);
  const feeder = createFeederModule(deps);
  const runs = createRunsModule(deps);
  const currentLoop = createCurrentLoopModule(deps);
  const settings = createSettingsModule(deps);

  // The settings view loads its data when the user navigates to it (and on
  // boot). It is never refreshed while it is shown, so edits in progress are
  // never overridden. To refresh, navigate away and back.
  const nav = createNavModule({
    api,
    el,
    onShow: (view) => {
      if (view === "settings") settings.refresh();
      if (view === "chat") chat.refresh();
    },
  });

  confirmDialogue.wire();
  nav.wire();
  goals.wire();
  chat.wire();
  feeder.wire();
  runs.wire();
  currentLoop.wire();
  settings.wire();
  // Deep-link support: open the view named by the URL hash (e.g. #chat),
  // falling back to the goals view for an empty or unknown hash.
  nav.show(nav.viewFromHash() || "goals");

  goals.refresh();
  chat.refresh();
  feeder.refreshStatus();
  feeder.pollLog();
  runs.refresh();
  currentLoop.refresh();
  settings.refresh();

  setInterval(goals.refresh, 5000);
  setInterval(feeder.refreshStatus, 3000);
  setInterval(feeder.pollLog, 2000);
  setInterval(() => {
    if (nav.active() === "logs") runs.refresh();
  }, 10000);
  setInterval(() => {
    if (nav.active() === "current-loop") currentLoop.refresh();
  }, 10000);

  // Close the event stream when the page is hidden so the server's SSE
  // handler thread notices the dead connection and exits.
  window.addEventListener("pagehide", () => stream.close());
})();
