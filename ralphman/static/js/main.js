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
    // board (features-first: columns hold feature cards; detail lives
    // in the feature/goal dialogs)
    boardColumns: {
      draft: document.getElementById("board-col-draft"),
      running: document.getElementById("board-col-running"),
      reviewing: document.getElementById("board-col-reviewing"),
      complete: document.getElementById("board-col-complete"),
      attention: document.getElementById("board-col-attention"),
    },
    boardMessage: document.getElementById("board-message"),
    // Feature dialog.
    featureDialog: document.getElementById("feature-dialog"),
    featureDialogTitle: document.getElementById("feature-dialog-title"),
    featureEditForm: document.getElementById("feature-edit-form"),
    featureEditTitle: document.getElementById("feature-edit-title"),
    featureEditDescription: document.getElementById("feature-edit-description"),
    featureGoals: document.getElementById("feature-goals"),
    featurePipeline: document.getElementById("feature-pipeline"),
    featureHistory: document.getElementById("feature-history"),
    featureTabGoals: document.getElementById("feature-tab-goals"),
    featureTabPipeline: document.getElementById("feature-tab-pipeline"),
    featureTabHistory: document.getElementById("feature-tab-history"),
    btnFeatureEdit: document.getElementById("btn-feature-edit"),
    btnSaveFeature: document.getElementById("btn-feature-save"),
    btnFeatureStop: document.getElementById("btn-feature-stop"),
    btnFeatureClose: document.getElementById("btn-feature-close"),
    // Goal dialog.
    goalDialog: document.getElementById("goal-dialog"),
    goalDialogTitle: document.getElementById("goal-dialog-title"),
    goalEditForm: document.getElementById("goal-edit-form"),
    goalEditTitle: document.getElementById("goal-edit-title"),
    goalEditDescription: document.getElementById("goal-edit-description"),
    goalEditGoal: document.getElementById("goal-edit-goal"),
    goalEvents: document.getElementById("goal-events"),
    goalHistory: document.getElementById("goal-history"),
    goalThinking: document.getElementById("goal-thinking"),
    goalTabEvents: document.getElementById("goal-tab-events"),
    goalTabHistory: document.getElementById("goal-tab-history"),
    btnGoalEdit: document.getElementById("btn-goal-edit"),
    btnSaveGoal: document.getElementById("btn-goal-save"),
    btnGoalStop: document.getElementById("btn-goal-stop"),
    btnGoalClose: document.getElementById("btn-goal-close"),
    // The single system-level Start work / Stop work switch.
    btnSystemStart: document.getElementById("btn-system-start"),
    btnSystemStop: document.getElementById("btn-system-stop"),
    systemStatus: document.getElementById("system-status"),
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
    settingProgressPromptLimit: document.getElementById("setting-progress-prompt-limit"),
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
        board.refreshSystem();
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
  board.refreshSystem();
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
  // The board view keeps its system status fresh while it is shown.
  setInterval(() => {
    if (nav.active() === "board") board.refreshSystem();
  }, 5000);

  // Close the event stream when the page is hidden so the server's SSE
  // handler thread notices the dead connection and exits.
  window.addEventListener("pagehide", () => stream.close());
})();
