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
    btnDeleteChat: document.getElementById("btn-delete-chat"),
    btnStopChat: document.getElementById("btn-stop-chat"),
    // board
    boardColumns: {
      backlog: document.getElementById("board-col-backlog"),
      todo: document.getElementById("board-col-todo"),
      wip: document.getElementById("board-col-wip"),
      done: document.getElementById("board-col-done"),
      failed: document.getElementById("board-col-failed"),
    },
    boardMessage: document.getElementById("board-message"),
    boardDetail: document.getElementById("board-detail"),
    boardDetailEmpty: document.getElementById("board-detail-empty"),
    boardTitle: document.getElementById("board-title"),
    boardEditForm: document.getElementById("board-edit-form"),
    boardEditTitle: document.getElementById("board-edit-title"),
    boardEditDescription: document.getElementById("board-edit-description"),
    boardEditGoal: document.getElementById("board-edit-goal"),
    boardEvents: document.getElementById("board-events"),
    boardHistory: document.getElementById("board-history"),
    boardThinking: document.getElementById("board-thinking"),
    boardTabEvents: document.getElementById("board-tab-events"),
    boardTabHistory: document.getElementById("board-tab-history"),
    boardNewTitle: document.getElementById("board-new-title"),
    boardNewDescription: document.getElementById("board-new-description"),
    boardNewGoal: document.getElementById("board-new-goal"),
    btnNewCard: document.getElementById("btn-new-card"),
    btnEditCard: document.getElementById("btn-edit-card"),
    btnDeleteCard: document.getElementById("btn-delete-card"),
    btnSaveCard: document.getElementById("btn-save-card"),
    btnSchedulerStart: document.getElementById("btn-scheduler-start"),
    btnSchedulerStop: document.getElementById("btn-scheduler-stop"),
    schedulerStatus: document.getElementById("scheduler-status"),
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
    // settings
    settingsForm: document.getElementById("settings-form"),
    settingModel: document.getElementById("setting-model"),
    settingBaseUrl: document.getElementById("setting-base-url"),
    settingMaxIterations: document.getElementById("setting-max-iterations"),
    settingMaxSteps: document.getElementById("setting-max-steps"),
    settingProgressSteps: document.getElementById("setting-progress-steps"),
    settingCommandTimeout: document.getElementById("setting-command-timeout"),
    settingMaxOutput: document.getElementById("setting-max-output"),
    settingMaxTokens: document.getElementById("setting-max-tokens"),
    settingPollInterval: document.getElementById("setting-poll-interval"),
    settingKillGraceTimeout: document.getElementById("setting-kill-grace-timeout"),
    settingTaskkillTimeout: document.getElementById("setting-taskkill-timeout"),
    settingMaxWriteSize: document.getElementById("setting-max-write-size"),
    settingMaxEditHunks: document.getElementById("setting-max-edit-hunks"),
    settingBoardQueryLimit: document.getElementById("setting-board-query-limit"),
    settingBoardSearchLimit: document.getElementById("setting-board-search-limit"),
    settingInterval: document.getElementById("setting-interval"),
    settingVerbose: document.getElementById("setting-verbose"),
    settingChatSystemPrompt: document.getElementById("setting-chat-system-prompt"),
    settingChatDuplicateStopAt: document.getElementById("setting-chat-duplicate-stop-at"),
    settingLoopPrompt: document.getElementById("setting-loop-prompt"),
    settingMaxPipelineRounds: document.getElementById("setting-max-pipeline-rounds"),
    pipelineSteps: document.getElementById("pipeline-steps"),
    btnAddPipelineStep: document.getElementById("btn-add-pipeline-step"),
    settingsMessage: document.getElementById("settings-message"),
    btnSaveSettings: document.getElementById("btn-save-settings"),
    btnResetSettings: document.getElementById("btn-reset-settings"),
    // nav
    views: {
      goals: document.getElementById("goals-view"),
      chat: document.getElementById("chat-view"),
      board: document.getElementById("board-view"),
      feeder: document.getElementById("feeder-view"),
      settings: document.getElementById("settings-view"),
      logs: document.getElementById("logs-view"),
    },
    navButtons: Array.from(document.querySelectorAll("nav.side-nav button")),
  };

  // The in-app confirmation dialogue is a <confirm-dialog> custom
  // element in the page; ask() is its public API.
  const confirmDialog = document.querySelector("confirm-dialog");

  // The single Server-Sent Events stream shared by every view. It is
  // attached to the selected chat by the chat module and closed when the
  // page is hidden (tab close / navigation away).
  const stream = createEventStream({ api });

  const deps = { api, el, confirm: (message, options) => confirmDialog.ask(message, options), stream };

  const goals = createGoalsModule(deps);
  const chat = createChatModule(deps);
  const board = createBoardModule(deps);
  const feeder = createFeederModule(deps);
  const runs = createRunsModule(deps);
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
      if (view === "board") {
        board.refresh();
        board.refreshScheduler();
      }
    },
  });

  nav.wire();
  goals.wire();
  chat.wire();
  board.wire();
  feeder.wire();
  runs.wire();
  settings.wire();
  // Deep-link support: open the view named by the URL hash (e.g. #chat),
  // falling back to the goals view for an empty or unknown hash.
  nav.show(nav.viewFromHash() || "goals");

  goals.refresh();
  chat.refresh();
  board.refresh();
  board.refreshScheduler();
  feeder.refreshStatus();
  feeder.pollLog();
  runs.refresh();
  settings.refresh();

  setInterval(goals.refresh, 5000);
  setInterval(feeder.refreshStatus, 3000);
  setInterval(feeder.pollLog, 2000);
  setInterval(() => {
    if (nav.active() === "logs") runs.refresh();
  }, 10000);
  // The board view keeps its scheduler status fresh while it is shown.
  setInterval(() => {
    if (nav.active() === "board") board.refreshScheduler();
  }, 5000);

  // Close the event stream when the page is hidden so the server's SSE
  // handler thread notices the dead connection and exits.
  window.addEventListener("pagehide", () => stream.close());
})();
