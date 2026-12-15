"use strict";

// Board view: a full-width, features-first Kanban. The five columns
// (draft, running, reviewing, complete, attention) hold FEATURE cards;
// each feature's goals render nested inside its card as a compact list.
// All detail/edit actions happen in dialogs: the feature dialog (edit,
// goal list, pipeline runs + proposals read-only, history) and the goal
// dialog (the old side-pane card detail: events, history, editing).
//
// The goal dialog has three tabs, in order:
//   Goal    — the default tab: the full goal body, the latest progress
//             record, tags (editable inline for backlog cards), links
//             (clicking one opens the linked goal's dialog) and the
//             comment thread (add allowed in every column). Body and
//             progress come from the card fetch on open; tags/links/
//             comments load on first activation.
//   Events  — the goal DB's event thread (replay + live SSE rows).
//   History — the card's column-transition history.
//
// The server is the source of truth: every mutation goes through the
// board API and the UI reconciles from `board`-channel SSE events
// (feature_created / feature_updated / feature_moved / feature_deleted /
// feature_stop_requested / card_* / scheduler_status). The goal dialog
// replays events from the goal DB (GET /api/board/cards/<id>/events) and
// appends live rows from the `card-<id>` SSE channel, deduped by seq —
// the same replay/dedupe pattern chat.js uses.
//
// Manual creation is gone from the UI: the chat bot is the only creator
// (the API endpoints remain for the chat tools).

function createBoardModule(deps) {
  const { api, confirm: confirmFn, stream } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    // Columns hold feature cards; detail lives in the feature/goal dialogs.
    boardColumns: {
      draft: byId("board-col-draft"),
      running: byId("board-col-running"),
      reviewing: byId("board-col-reviewing"),
      complete: byId("board-col-complete"),
      attention: byId("board-col-attention"),
    },
    boardMessage: byId("board-message"),
    // Feature dialog.
    featureDialog: byId("feature-dialog"),
    featureDialogTitle: byId("feature-dialog-title"),
    featureEditForm: byId("feature-edit-form"),
    featureEditTitle: byId("feature-edit-title"),
    featureEditDescription: byId("feature-edit-description"),
    featureDescription: byId("feature-description"),
    featureGoals: byId("feature-goals"),
    featurePipeline: byId("feature-pipeline"),
    featureHistory: byId("feature-history"),
    featureTabGoals: byId("feature-tab-goals"),
    featureTabPipeline: byId("feature-tab-pipeline"),
    featureTabHistory: byId("feature-tab-history"),
    btnFeatureAskAgent: byId("btn-feature-ask-agent"),
    featureDialogCluster: byId("feature-dialog-cluster"),
    btnFeatureEdit: byId("btn-feature-edit"),
    btnSaveFeature: byId("btn-feature-save"),
    btnFeatureStop: byId("btn-feature-stop"),
    btnFeatureClose: byId("btn-feature-close"),
    // Goal dialog.
    goalDialog: byId("goal-dialog"),
    goalDialogTitle: byId("goal-dialog-title"),
    goalEditForm: byId("goal-edit-form"),
    goalEditTitle: byId("goal-edit-title"),
    goalEditDescription: byId("goal-edit-description"),
    goalEditGoal: byId("goal-edit-goal"),
    // Goal dialog: the "Goal" tab and its blocks.
    goalDetail: byId("goal-detail"),
    goalDetailTitle: byId("goal-detail-title"),
    goalDetailDescription: byId("goal-detail-description"),
    goalDetailBody: byId("goal-detail-body"),
    goalDetailProgress: byId("goal-detail-progress"),
    goalDetailTags: byId("goal-detail-tags"),
    goalDetailLinks: byId("goal-detail-links"),
    goalDetailComments: byId("goal-detail-comments"),
    goalEventsWrap: byId("goal-events-wrap"),
    goalEventsRail: byId("goal-events-rail"),
    goalEvents: byId("goal-events"),
    goalHistory: byId("goal-history"),
    goalThinking: byId("goal-thinking"),
    goalTabGoal: byId("goal-tab-goal"),
    goalTabEvents: byId("goal-tab-events"),
    goalTabHistory: byId("goal-tab-history"),
    btnGoalAskAgent: byId("btn-goal-ask-agent"),
    goalDialogCluster: byId("goal-dialog-cluster"),
    btnGoalEdit: byId("btn-goal-edit"),
    btnSaveGoal: byId("btn-goal-save"),
    btnGoalStop: byId("btn-goal-stop"),
    btnGoalClose: byId("btn-goal-close"),
    // The single system-level Start work / Stop work switch.
    btnSystemStart: byId("btn-system-start"),
    btnSystemStop: byId("btn-system-stop"),
    systemStatus: byId("system-status"),
  };

  // Feature statuses, in board-column order (mirrors board.FEATURE_STATUSES).
  // The history-row labels for these statuses live in board-pipeline.js
  // (COLUMN_LABELS); the goal labels live in board-helpers.js.
  const COLUMNS = ["draft", "running", "reviewing", "complete", "attention"];
  // Goal columns, in board order (mirrors board.COLUMNS). The column
  // labels and the history-row reason labels live in board-helpers.js
  // (shared with the dialog modules).
  const GOAL_COLUMNS = ["backlog", "todo", "wip", "done", "failed"];
  const DESC_MAX = 160;

  const state = {
    // status -> [feature] (server order within each status).
    columns: { draft: [], running: [], reviewing: [], complete: [], attention: [] },
    // The feature whose dialog is open (id), or null.
    selectedFeature: null,
    // The goal (card) whose dialog is open (id), or null. The goal
    // dialog's own state (events, iterations, tabs, tags/links/comments,
    // edit form) is private to board-goal-dialog.js.
    selectedGoal: null,
    // System status: the combined scheduler + coordinator state.
    system: {
      running: false,
      currentCardId: null,
      currentFeatureId: null,
      coordinatorRunning: false,
    },
    featureTab: "goals",
    dragging: null,        // { id, from } while a drag is in flight
    // Seq-keyed expansion state for collapsible event bubbles. Shared
    // by the goal dialog's event thread (board-goal-dialog.js) and the
    // pipeline transcript, exactly as in the pre-split code.
    expandedSeqs: new Set(),
  };

  // The feature dialog's pipeline section: its own module
  // owns the pipeline payload, the per-step transcript state and the
  // expanded run ids; board.js keeps the selection
  // (`selectedFeature`), the tab state, the SSE wiring and the dialog
  // shell, and delegates through this facade. The shared builders it
  // needs (setMessage, buildEventNode, buildHistoryRow) live in
  // board-helpers.js and are read as shared globals.
  const pipeline = createPipelineModule({
    api,
    el,
    expandedSeqs: state.expandedSeqs,
    shared: {
      getSelectedFeature: () => state.selectedFeature,
      getFeatureTab: () => state.featureTab,
      setFeatureTab: (tab) => { state.featureTab = tab; },
      findFeature,
      refresh,
      renderFeatureDialog: (feature) => featureDialog.render(feature),
      openGoal: (cardId) => goalDialog.open(cardId),
    },
  });

  // The ask-agent action menus (one per dialog): the menu module owns
  // the popover (option rendering from the server's declarative maps,
  // the ask-question text collector); board.js owns which card the
  // dialog shows and the navigation callback. The menus live in their
  // own module (board-action-menu.js) so the dialog modules stay lean.
  // Navigate to the chat the ask-agent endpoint returned: close the open
  // dialog first (so the user does not land back on the board), switch to
  // the chat view through the nav seam main.js provides, then open the
  // chat. Without the nav seam (e.g. a board booted in isolation) the id
  // is only reported on the message line.
  function openChatForCard(chatId) {
    if (state.selectedFeature) featureDialog.close();
    if (state.selectedGoal) goalDialog.close();
    const nav = deps.nav;
    if (!nav) {
      setMessage("Agent chat opened: " + chatId);
      return;
    }
    nav.show("chat");
    const chatModule = nav.module("chat");
    if (!chatModule) {
      setMessage("Agent chat opened: " + chatId);
      return;
    }
    // open() reports its own fetch errors on the chat message line;
    // fire-and-forget is fine here (the board's line stays clean).
    chatModule.open(chatId);
  }

  const featureActionMenu = createBoardActionMenuModule({
    api,
    el: {
      btnAskAgent: el.btnFeatureAskAgent,
      btnCluster: el.featureDialogCluster,
      dialog: el.featureDialog,
    },
    shared: {
      getCardKind: () => "feature",
      getCardId: () => state.selectedFeature,
      getState: () => {
        const feature = findFeature(state.selectedFeature);
        return feature ? feature.status : null;
      },
    },
    onAsk: openChatForCard,
  });

  const goalActionMenu = createBoardActionMenuModule({
    api,
    el: {
      btnAskAgent: el.btnGoalAskAgent,
      btnCluster: el.goalDialogCluster,
      dialog: el.goalDialog,
    },
    shared: {
      getCardKind: () => "goal",
      getCardId: () => state.selectedGoal,
      getState: () => {
        const card = findGoalCard(state.selectedGoal);
        return card ? card.column : null;
      },
    },
    onAsk: openChatForCard,
  });

  // The feature dialog: its own module owns the dialog's
  // rendering and mutation (title/description, edit form, goal list,
  // dialog buttons); board.js keeps the selection
  // (`selectedFeature`), the tab state, the SSE wiring and the Stop
  // action, and delegates through this facade. The pipeline section
  // and the tab switcher live in board-pipeline.js and are
  // handed in as the `pipeline` facade. The shared builders it needs
  // (setMessage) live in board-helpers.js. The ask-agent menu
  // instance (board-action-menu.js) is handed in for its wire() only.
  const featureDialog = createFeatureDialogModule({
    api,
    el,
    actionMenu: featureActionMenu,
    shared: {
      getSelectedFeature: () => state.selectedFeature,
      setSelectedFeature: (id) => { state.selectedFeature = id; },
      getSystem: () => state.system,
      findFeature,
      attachStreams,
      refresh,
      stopFeature,
      openGoal: (cardId) => goalDialog.open(cardId),
    },
    pipeline,
  });

  // The goal dialog: its own module owns the dialog's state
  // and rendering; board.js keeps the selection (`selectedGoal`), the
  // SSE wiring and the Stop button, and delegates through this facade.
  // The shared builders it needs (setMessage, buildEventNode,
  // buildHistoryRow) live in board-helpers.js and are read as shared
  // globals. The ask-agent menu instance (board-action-menu.js) is
  // handed in for its wire() only.
  const goalDialog = createGoalDialogModule({
    api,
    el,
    actionMenu: goalActionMenu,
    expandedSeqs: state.expandedSeqs,
    shared: {
      getSelectedGoal: () => state.selectedGoal,
      setSelectedGoal: (id) => { state.selectedGoal = id; },
      getSystem: () => state.system,
      findGoalCard,
      attachStreams,
      refresh,
      setRunning,
    },
  });

  // -- helpers -------------------------------------------------------------

  function findFeature(id) {
    for (const column of COLUMNS) {
      const feature = state.columns[column].find((f) => f.id === id);
      if (feature) return feature;
    }
    return null;
  }

  // truncate and formatDate live in format.js; setMessage lives in
  // board-helpers.js (both loaded before this file).

  // -- board rendering ------------------------------------------------------

  // Keyed rendering (dom.js renderList): every board SSE event refetches
  // and re-renders, but existing cards are updated in place — the node
  // objects survive, so scroll position, hover state and in-flight drags
  // are not destroyed by the churn.
  //
  // The five columns are reconciled as ONE keyed list, not five separate
  // renderList calls: a feature that moves between columns must keep its
  // node, and per-column renderList calls would each only see their own
  // container's children (the draft column would drop the moved card
  // before the running column ever saw it). Instead we build one flat
  // item list in column order and hand it to dom.js renderListInto, which
  // reconciles it against a pool of all cards currently on the board and
  // places each node into the column containerOf() returns.
  function renderBoard() {
    const items = [];
    for (const column of COLUMNS) {
      for (const feature of state.columns[column] || []) {
        items.push({ feature, column, args: [feature, column] });
      }
    }
    renderListInto(
      COLUMNS.map((column) => el.boardColumns[column]),
      items,
      (item) => item.feature.id,
      (item) => buildFeatureCard(item.feature, item.column),
      (item) => el.boardColumns[item.column]);
    renderSystem();
  }

  // One feature card: title, description snippet, needs-attention
  // indicator, goal count + per-column summary, round counter, the
  // nested goal list, and the Stop button while a loop is in flight.
  // Built once per feature id; later renders call `update` to mutate
  // the node in place (the dragstart handler reads the current feature
  // and column from the node's dataset, so a moved card keeps working).
  function buildFeatureCard(feature, column) {
    const title = h("div", { class: "board-card-title" });
    const attention = h("div", {
      class: "board-feature-attention",
      text: "\u26a0 needs attention",
      hidden: true,
    });
    const desc = h("div", { class: "board-card-desc" });
    const summary = h("div", { class: "board-feature-summary" });
    const roundLine = h("div", { class: "board-feature-rounds" });
    // The nested goal list: a compact row per goal (title, column
    // state, failed indicator). Clicking a goal opens the goal dialog.
    // Keyed by goal id, like the columns themselves.
    const goals = h("div", { class: "board-feature-goals" });
    // The Stop button appears only while this feature's loop runs.
    const stop = h("button", {
      type: "button",
      class: "danger board-card-stop",
      text: "Stop",
      on: { click: (event) => {
        event.stopPropagation();
        stopFeature(div.dataset.featureId);
      } },
    });
    const div = h("div", {
      class: "board-card board-feature board-feature-" + column,
      dataset: { featureId: feature.id, column: column },
      // Every feature card is draggable; the server refuses a move out
      // of `running` while a goal loop is in flight.
      draggable: true,
      on: {
        dragstart: (event) => {
          onDragStart(event, findFeature(div.dataset.featureId),
            div.dataset.column);
        },
        dragend: onDragEnd,
        // Clicking the card opens the feature dialog.
        click: () => featureDialog.open(div.dataset.featureId),
      },
    }, title, attention, desc, summary, roundLine, goals, stop);

    function update(next, nextColumn) {
      div.dataset.column = nextColumn;
      div.className = "board-card board-feature board-feature-" + nextColumn;
      title.textContent = displayName(next);
      setHidden(attention, !next.needs_attention);
      desc.textContent = next.description
        ? truncate(next.description, DESC_MAX) : "";
      setHidden(desc, !next.description);
      summary.textContent = goalSummary(next);
      const rounds = roundCount(next);
      roundLine.textContent = rounds === 1
        ? "1 pipeline round" : rounds + " pipeline rounds";
      setHidden(roundLine, rounds <= 0);
      renderList(goals, next.cards || [], (goal) => goal.id,
        (goal) => buildGoalRow(goal, {
          onRowClick: (goalId) => goalDialog.open(goalId),
        }));
      setHidden(stop, nextColumn !== "running");
    }

    update(feature, column);
    return { key: feature.id, node: div, update };
  }

  // "3 goals: 1 done, 2 todo" — the per-column goal summary. Empty
  // features read "No goals".
  function goalSummary(feature) {
    const cards = feature.cards || [];
    if (cards.length === 0) return "No goals";
    const counts = {};
    for (const card of cards) counts[card.column] = (counts[card.column] || 0) + 1;
    const parts = [];
    for (const column of GOAL_COLUMNS) {
      if (counts[column]) {
        parts.push(counts[column] + " " + GOAL_COLUMN_LABELS[column]);
      }
    }
    return cards.length + (cards.length === 1 ? " goal: " : " goals: ")
      + parts.join(", ");
  }

  // The feature's pipeline round counter: the highest round number seen
  // across its pipeline runs (0 when no pipeline has run).
  function roundCount(feature) {
    let max = 0;
    for (const run of (feature.pipeline && feature.pipeline.runs) || []) {
      if ((run.round || 0) > max) max = run.round;
    }
    return max;
  }

  // The nested goal row builder lives in board-helpers.js
  // (buildGoalRow); board.js passes the row-click handler that opens
  // the goal dialog.

  // -- drag and drop --------------------------------------------------------

  function onDragStart(event, feature, column) {
    state.dragging = { id: feature.id, from: column };
    if (event.dataTransfer) {
      try {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", feature.id);
      } catch (err) { /* older test doubles may lack setData */ }
    }
  }

  function onDragEnd() {
    state.dragging = null;
  }

  function onDragOver(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    if (event.dataTransfer) {
      try { event.dataTransfer.dropEffect = "move"; } catch (err) { /* ignore */ }
    }
  }

  function onDrop(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    const drag = state.dragging;
    state.dragging = null;
    const feature = findFeature(drag.id);
    // Dropping a feature back where it started is a no-op (no move call).
    // A feature that moved columns mid-drag is still sent: the server is
    // authoritative and refuses it (e.g. out of running while in flight).
    if (feature && feature.status === column && drag.from === column) return;
    moveFeature(drag.id, column);
  }

  // -- moves -----------------------------------------------------------------

  // Position for a feature dropped at the end of `column`: past the last
  // feature currently there. The server inserts at the midpoint between
  // neighbours (or appends when the slot is past the end).
  function endPosition(column) {
    const features = state.columns[column] || [];
    const last = features[features.length - 1];
    return last ? last.position + 1 : 1;
  }

  // Move a feature to a status (appended at the end). The server is
  // authoritative: on success the SSE `feature_moved` event re-renders
  // the board; on failure the error is shown and the next refresh
  // reconciles.
  async function moveFeature(featureId, status, position) {
    if (position === undefined) position = endPosition(status);
    try {
      await api.moveFeature(featureId, status, position);
      setMessage("");
    } catch (err) {
      logClientError("board move feature", err);
      await refresh();
      setMessage(err.message, "error");
    }
  }

  // -- system controls ---------------------------------------------------------

  // The single Start work / Stop work switch. What it starts/stops under
  // the hood (scheduler + coordinator) is transparent to the UI: the
  // button drives the system-level endpoints only.
  function renderSystem() {
    const running = Boolean(state.system.running);
    if (el.btnSystemStart) el.btnSystemStart.disabled = running;
    if (el.btnSystemStop) el.btnSystemStop.disabled = !running;
    if (el.systemStatus) {
      const current = state.system.currentCardId;
      const card = current ? findGoalCard(current) : null;
      el.systemStatus.textContent = running
        ? "Working" + (card ? ": " + card.title : "")
        : "Stopped";
      el.systemStatus.classList.toggle("running", running);
    }
  }

  // Find a goal (card) across every feature's nested list.
  function findGoalCard(cardId) {
    for (const column of COLUMNS) {
      for (const feature of state.columns[column]) {
        const card = (feature.cards || []).find((c) => c.id === cardId);
        if (card) return card;
      }
    }
    return null;
  }

  // Fetch the system status (scheduler + coordinator) and re-render the
  // controls. Exposed so main.js can poll it while the board view is
  // active.
  async function refreshSystem() {
    try {
      const data = await api.schedulerStatus();
      state.system = {
        running: Boolean(data.running),
        currentCardId: data.currentCardId || null,
        currentFeatureId: (data.coordinator && data.coordinator.currentFeatureId) || null,
        coordinatorRunning: Boolean(data.coordinator && data.coordinator.running),
      };
    } catch (err) {
      // Keep the last known status; the board refresh will retry.
      return;
    }
    renderSystem();
  }

  // The server publishes a `scheduler_status` board event on start/stop,
  // which reconciles the controls via refresh(); the local status update
  // here is only a fallback for when the SSE channel is not attached.
  async function startSystem() {
    try {
      await api.systemStart();
      setMessage("");
      state.system.running = true;
      renderSystem();
    } catch (err) {
      logClientError("board start system", err);
      setMessage(err.message, "error");
    }
    await refreshSystem();
  }

  async function stopSystem() {
    try {
      await api.systemStop();
      setMessage("");
      state.system.running = false;
      renderSystem();
    } catch (err) {
      logClientError("board stop system", err);
      setMessage(err.message, "error");
    }
    await refreshSystem();
  }

  // Per-feature stop: stops the feature's running goal loop. After the
  // stop lands the feature becomes movable again.
  async function stopFeature(featureId) {
    try {
      const result = await api.stopFeature(featureId);
      setMessage((result && result.message) || "Loop stop requested.");
    } catch (err) {
      logClientError("board stop feature", err);
      setMessage(err.message, "error");
    }
  }

  // -- feature dialog -------------------------------------------------------
  //
  // The feature dialog's rendering and mutation live in
  // board-feature-dialog.js; board.js delegates through the
  // `featureDialog` facade. What stays here is the selection
  // (`selectedFeature`), the SSE wiring and the Stop action.

  // -- feature dialog: pipeline section -------------------------------------
  //
  // The pipeline section, its history tab and the tab switcher live in
  // board-pipeline.js; board.js delegates through the
  // `pipeline` facade. The shared history-row builder lives in
  // board-helpers.js (both dialogs use it). The duration formatter
  // lives in format.js.

  // -- SSE wiring ----------------------------------------------------------------

  function wireStream() {
    if (!stream) return;
    // Board channel: feature/card lifecycle and system status. The server
    // is authoritative — every event triggers a refresh so the board
    // always reflects the database, not the local mutation. On
    // card-/feature- streams the server multiplexes the board base
    // layer into the same connection, wrapping each board event as
    // {channel: "board", type, data}; unwrap it so the handler sees the
    // same shape on every channel (the live-update win: a card_moved
    // refreshes the board even while the goal dialog is open).
    stream.subscribe("board", (payload) => {
      const type = payload && payload.type;
      const data = payload && payload.data;
      if (type === "feature_deleted" && data
          && data.featureId === state.selectedFeature) {
        featureDialog.close();
      }
      if (type === "card_deleted" && data && data.cardId === state.selectedGoal) {
        goalDialog.close();
      }
      // Pipeline events mirrored on the board channel: the
      // feature dialog reconciles them in place when it is open.
      if (type === "pipeline_run_started" || type === "pipeline_run_finished"
          || type === "pipeline_step_finished"
          || type === "proposal_materialized") {
        pipeline.onPipelineEvent(type, data);
      }
      if (type === "scheduler_status" && data) {
        state.system = {
          running: Boolean(data.running),
          currentCardId: data.currentCardId || null,
          currentFeatureId: (data.coordinator && data.coordinator.currentFeatureId) || null,
          coordinatorRunning: Boolean(data.coordinator && data.coordinator.running),
        };
        renderSystem();
      }
      refresh();
    });
    // Card channel: new goal-DB event rows for the selected goal. The
    // overlay is per-card, so every card_event belongs to the selected
    // goal; dedupe by seq handles overlap with the paged replay. Board
    // lifecycle events are NOT seq-deduped (they are not log rows on
    // this channel) and stay that way.
    stream.subscribe("card_event", (event) => {
      if (!state.selectedGoal || !event) return;
      goalDialog.appendEvent(event);
      if (isRunningKind(event.kind)) setRunning(true);
      if (TERMINAL_KINDS.has(event.kind)) setRunning(false);
      // Keep the iteration rail current while the loop runs:
      // an iteration boundary changes the table's rows.
      if (event.kind === "iteration_start"
          || event.kind === "iteration_end") {
        goalDialog.loadGoalIterations(state.selectedGoal);
      }
    });
    // Pipeline events: the feature channel carries the
    // run/step/proposal lifecycle events; the board channel mirrors
    // them wrapped as {type, data} (handled in the board handler).
    for (const eventType of ["pipeline_run_started",
                             "pipeline_run_finished",
                             "pipeline_step_finished",
                             "proposal_materialized"]) {
      stream.subscribe(eventType, (payload) => {
        pipeline.onPipelineEvent(eventType, payload);
      });
    }
    // Live transcript rows: the feature channel carries the raw
    // pipeline_events rows (stepId + the goal-event shape).
    stream.subscribe("pipeline_event", (event) => {
      pipeline.onPipelineEventRow(event);
    });
  }

  // Attach the stream's channel for the current selection. The board
  // channel (feature/card lifecycle + system status) is the default;
  // the per-card channel follows the goal dialog and the per-feature
  // pipeline channel follows the feature dialog. The most
  // specific selection wins, but the channel is no longer exclusive:
  // the server multiplexes the board base layer onto card-/feature-
  // connections, so board-level events keep arriving (and keep
  // triggering refresh()) while a dialog is open.
  function attachStreams() {
    if (!stream) return;
    let channel = "board";
    if (state.selectedGoal) channel = "card-" + state.selectedGoal;
    else if (state.selectedFeature) {
      channel = "feature-" + state.selectedFeature;
    }
    stream.attachChannel(channel);
  }

  const RUNNING_KINDS = new Set([
    "iteration_start", "model_message", "tool_call", "tool_result",
    "duplicate_warning", "progress_phase", "reflection",
  ]);

  const TERMINAL_KINDS = new Set([
    "complete", "blocked", "error", "stopped", "max_iterations",
  ]);

  function isRunningKind(kind) {
    return RUNNING_KINDS.has(kind);
  }

  // The thinking indicator: shown while the selected goal's loop is
  // running (wip column with a live scheduler), cleared on terminal kinds.
  function setRunning(running) {
    setHidden(el.goalThinking, !running);
  }

  // -- refresh --------------------------------------------------------------------

  async function refresh() {
    try {
      const data = await api.listFeatures();
      const grouped = { draft: [], running: [], reviewing: [], complete: [], attention: [] };
      for (const feature of data.features || []) {
        const column = grouped[feature.status] ? feature.status : "draft";
        grouped[column].push(feature);
      }
      state.columns = grouped;
    } catch (err) {
      logClientError("board refresh", err);
      setMessage(err.message, "error");
      return;
    }
    // The selected feature may have been deleted elsewhere; drop it.
    if (state.selectedFeature && !findFeature(state.selectedFeature)) {
      featureDialog.close();
    }
    // The selected goal may have left the board (deleted); drop it.
    if (state.selectedGoal && !findGoalCard(state.selectedGoal)) {
      goalDialog.close();
    }
    renderBoard();
    goalDialog.sync();
    // Keep the running feature's thinking indicator in sync with the
    // server: a wip goal with a running scheduler is running; anything
    // else is not.
    if (state.selectedGoal) {
      const card = findGoalCard(state.selectedGoal);
      setRunning(Boolean(card && card.column === "wip"
        && state.system.running));
      // The refresh also keeps the iteration rail current,
      // covering iteration boundaries the SSE channel may have missed.
      goalDialog.loadGoalIterations(state.selectedGoal);
    }
  }

  // -- wiring ----------------------------------------------------------------------

  function wire() {
    for (const column of COLUMNS) {
      const list = el.boardColumns[column];
      if (!list) continue;
      list.addEventListener("dragover", (event) => onDragOver(event, column));
      list.addEventListener("drop", (event) => onDrop(event, column));
    }
    el.btnSystemStart.addEventListener("click", startSystem);
    el.btnSystemStop.addEventListener("click", stopSystem);
    // Feature dialog: the dialog module wires its own buttons (close /
    // edit / save / stop); the tab switcher stays here because it
    // delegates to the pipeline module (board-pipeline.js).
    featureDialog.wire();
    el.featureTabGoals.addEventListener("click", () => pipeline.setFeatureTab("goals"));
    el.featureTabPipeline.addEventListener("click", () => pipeline.setFeatureTab("pipeline"));
    el.featureTabHistory.addEventListener("click", () => pipeline.setFeatureTab("history"));
    // Goal dialog: the dialog module wires its own buttons (close /
    // edit / save / tabs); Stop is a board-level action and stays here.
    goalDialog.wire();
    el.btnGoalStop.addEventListener("click", () => {
      if (state.selectedGoal) stopGoal(state.selectedGoal);
    });
    wireStream();
    attachStreams();
  }

  // Stop the selected goal's loop (per-card stop endpoint).
  async function stopGoal(cardId) {
    try {
      await api.stopCard(cardId);
      setMessage("Loop stop requested.");
    } catch (err) {
      logClientError("board stop goal", err);
      setMessage(err.message, "error");
    }
  }

  return {
    refresh, renderBoard,
    openFeature: featureDialog.open, closeFeature: featureDialog.close,
    openGoal: goalDialog.open, closeGoal: goalDialog.close,
    moveFeature, moveGoal: featureDialog.moveGoal,
    startSystem, stopSystem, stopFeature, stopGoal,
    setFeatureTab: pipeline.setFeatureTab, setGoalTab: goalDialog.setGoalTab,
    state, wire, refreshSystem,
    // Exposed for tests and the live-update wiring (the pipeline
    // section lives in board-pipeline.js).
    resolveAttention: pipeline.resolveAttention,
    onPipelineEvent: pipeline.onPipelineEvent,
    onPipelineEventRow: pipeline.onPipelineEventRow,
    loadStepTranscript: pipeline.loadStepTranscript,
    reloadPipeline: pipeline.reloadPipeline,
  };
}

// Registration (registry.js): the board view refreshes at boot and when
// navigated to (board + system status); its system status stays fresh on a
// 5s timer while the board view is shown.
registerView("board", createBoardModule, {
  viewId: "board-view",
  refresh: (mod) => { mod.refresh(); mod.refreshSystem(); },
  onShow: (mod) => { mod.refresh(); mod.refreshSystem(); },
  intervals: [
    { ms: 5000, run: (mod) => mod.refreshSystem(), whenActive: true },
  ],
});
