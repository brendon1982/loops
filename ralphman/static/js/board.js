"use strict";

// Board view: a full-width, features-first Kanban. The five columns
// (draft, running, reviewing, complete, attention) hold FEATURE cards;
// each feature's goals render nested inside its card as a compact list.
// All detail/edit actions happen in dialogs: the feature dialog (edit,
// goal list, pipeline runs + proposals read-only, history) and the goal
// dialog (the old side-pane card detail: events, history, editing).
//
// The goal dialog has three tabs (goal 42), in order:
//   Goal    — the default tab: the full goal body, the latest progress
//             record, the system prompt (collapsed), tags (editable
//             inline for backlog cards), links (clicking one opens the
//             linked goal's dialog) and the comment thread (add allowed
//             in every column). Body/progress/prompt come from the card
//             fetch on open; tags/links/comments load on first activation.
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
    // Goal dialog: the "Goal" tab (goal 42) and its six blocks.
    goalDetail: byId("goal-detail"),
    goalDetailBody: byId("goal-detail-body"),
    goalDetailProgress: byId("goal-detail-progress"),
    goalDetailPrompt: byId("goal-detail-prompt"),
    goalDetailPromptText: byId("goal-detail-prompt-text"),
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
  // The column labels live in board-pipeline.js (the feature dialog's
  // history tab is the only consumer).
  const COLUMNS = ["draft", "running", "reviewing", "complete", "attention"];
  // Goal columns, in board order (mirrors board.COLUMNS).
  const GOAL_COLUMNS = ["backlog", "todo", "wip", "done", "failed"];
  const GOAL_COLUMN_LABELS = {
    backlog: "backlog", todo: "todo", wip: "wip",
    done: "done", failed: "failed",
  };
  const REASON_LABELS = {
    create: "created", user: "moved by user", scheduler: "scheduler",
    recovery: "recovery", stop: "stopped", status: "status change",
  };
  const DESC_MAX = 160;

  const state = {
    // status -> [feature] (server order within each status).
    columns: { draft: [], running: [], reviewing: [], complete: [], attention: [] },
    // The feature whose dialog is open (id), or null.
    selectedFeature: null,
    // The goal (card) whose dialog is open (id), or null. The goal
    // dialog's own state (events, iterations, tabs, tags/links/comments,
    // edit form) is private to board-goal-dialog.js (goal 58).
    selectedGoal: null,
    // System status: the combined scheduler + coordinator state.
    system: {
      running: false,
      currentCardId: null,
      currentFeatureId: null,
      coordinatorRunning: false,
    },
    editingFeature: false,
    featureTab: "goals",
    dragging: null,        // { id, from } while a drag is in flight
    // Seq-keyed expansion state for collapsible event bubbles. Shared
    // by the goal dialog's event thread (board-goal-dialog.js) and the
    // pipeline transcript, exactly as in the pre-split code.
    expandedSeqs: new Set(),
  };

  // The feature dialog's pipeline section (goal 59): its own module
  // owns the pipeline payload, the per-step transcript state and the
  // expanded run ids; board.js keeps the selection
  // (`selectedFeature`), the tab state, the SSE wiring and the dialog
  // shell, and delegates through this facade. The shared builders it
  // needs (setMessage, buildEventNode) live in board-helpers.js; the
  // history-row builder and the duration formatter stay here (the goal
  // dialog uses them too) and are handed over here.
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
      renderFeatureDialog,
      openGoal: (cardId) => goalDialog.open(cardId),
    },
    boardHelpers: {
      setMessage,
      buildEventNode,
      buildHistoryRow,
      formatDurationSeconds,
    },
  });

  // The goal dialog (goal 58): its own module owns the dialog's state
  // and rendering; board.js keeps the selection (`selectedGoal`), the
  // SSE wiring and the Stop button, and delegates through this facade.
  // The shared builders it needs (setMessage, buildEventNode) live in
  // board-helpers.js; the history-row builder and the duration
  // formatter stay here (the feature dialog uses them too).
  const goalDialog = createGoalDialogModule({
    api,
    el,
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
    boardHelpers: {
      setMessage,
      buildEventNode,
      buildHistoryRow,
      formatDurationSeconds,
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

  // truncate, formatDate and setMessage live in board-helpers.js
  // (loaded before this file); setMessage takes the element map:
  // setMessage(text, severity, el).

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
  // item list in column order, reconcile it against a pool of all cards
  // currently on the board, and place each node into its column.
  function renderBoard() {
    const items = [];
    for (const column of COLUMNS) {
      for (const feature of state.columns[column] || []) {
        items.push({ feature, column });
      }
    }
    // The pool: every keyed card currently parented to a board column.
    const pool = new Map();
    for (const column of COLUMNS) {
      const list = el.boardColumns[column];
      if (!list) continue;
      for (const child of [...list.children]) {
        pool.set(child._domKey, child);
        list.removeChild(child);
      }
    }
    // Reconcile in column order; each node lands in its column container.
    let anchor = null; // next placed node that must follow the new order
    for (const { feature, column } of items) {
      const key = String(feature.id);
      let node = pool.get(key);
      if (node) {
        pool.delete(key);
        node._domData = feature;
        node._domUpdate(feature, column);
      } else {
        const built = buildFeatureCard(feature, column);
        node = built.node;
        node._domKey = key;
        node._domData = feature;
        node._domUpdate = built.update;
      }
      const list = el.boardColumns[column];
      if (!list) continue;
      const next = anchor ? anchor.nextSibling : null;
      if (node !== next) list.insertBefore(node, next);
      anchor = node;
    }
    // Whatever is left in the pool is stale: drop it.
    for (const node of pool.values()) {
      node.parentNode && node.parentNode.removeChild(node);
    }
    renderSystem();
  }

  // One feature card: title, description snippet, needs-attention
  // indicator, goal count + per-column summary, round counter, the
  // nested goal list, and the Stop button while a loop is in flight.
  // Built once per feature id; later renders call `update` to mutate
  // the node in place (the dragstart handler reads the current feature
  // and column from the node's dataset, so a moved card keeps working).
  function buildFeatureCard(feature, column) {
    const div = document.createElement("div");
    div.className = "board-card board-feature board-feature-" + column;
    div.dataset.featureId = feature.id;
    div.dataset.column = column;
    // Every feature card is draggable; the server refuses a move out of
    // `running` while a goal loop is in flight (goal 11 policy).
    div.draggable = true;
    div.addEventListener("dragstart", (event) => {
      onDragStart(event, findFeature(div.dataset.featureId), div.dataset.column);
    });
    div.addEventListener("dragend", onDragEnd);
    const title = document.createElement("div");
    title.className = "board-card-title";
    div.appendChild(title);
    const attention = document.createElement("div");
    attention.className = "board-feature-attention";
    attention.textContent = "\u26a0 needs attention";
    attention.hidden = true;
    div.appendChild(attention);
    const desc = document.createElement("div");
    desc.className = "board-card-desc";
    div.appendChild(desc);
    const summary = document.createElement("div");
    summary.className = "board-feature-summary";
    div.appendChild(summary);
    const roundLine = document.createElement("div");
    roundLine.className = "board-feature-rounds";
    div.appendChild(roundLine);
    // The nested goal list: a compact row per goal (title, column
    // state, failed indicator). Clicking a goal opens the goal dialog.
    // Keyed by goal id, like the columns themselves.
    const goals = document.createElement("div");
    goals.className = "board-feature-goals";
    div.appendChild(goals);
    // The Stop button appears only while this feature's loop runs.
    const stop = document.createElement("button");
    stop.type = "button";
    stop.className = "danger board-card-stop";
    stop.textContent = "Stop";
    stop.addEventListener("click", (event) => {
      event.stopPropagation();
      stopFeature(div.dataset.featureId);
    });
    div.appendChild(stop);
    // Clicking the card opens the feature dialog.
    div.addEventListener("click", () => openFeature(div.dataset.featureId));

    function update(next, nextColumn) {
      div.dataset.column = nextColumn;
      div.className = "board-card board-feature board-feature-" + nextColumn;
      title.textContent = next.title || "(untitled)";
      attention.hidden = !next.needs_attention;
      desc.textContent = next.description
        ? truncate(next.description, DESC_MAX) : "";
      desc.hidden = !next.description;
      summary.textContent = goalSummary(next);
      const rounds = roundCount(next);
      roundLine.textContent = rounds === 1
        ? "1 pipeline round" : rounds + " pipeline rounds";
      roundLine.hidden = rounds <= 0;
      renderList(goals, next.cards || [], (goal) => goal.id,
        (goal) => buildGoalRow(goal));
      stop.hidden = nextColumn !== "running";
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

  // One nested goal row: title, column state, failed indicator. Built
  // once per goal id; later renders call `update` to mutate it in place.
  function buildGoalRow(goal) {
    const row = document.createElement("div");
    row.className = "board-goal-row board-goal-" + (goal.column || "?");
    row.dataset.goalId = goal.id;
    const title = document.createElement("span");
    title.className = "board-goal-title";
    row.appendChild(title);
    const column = document.createElement("span");
    column.className = "board-goal-column";
    row.appendChild(column);
    const failed = document.createElement("span");
    failed.className = "board-goal-failed";
    failed.textContent = "\u2716 failed";
    row.appendChild(failed);
    // Clicking the goal opens the goal dialog (the feature card's own
    // click handler must not fire).
    row.addEventListener("click", (event) => {
      event.stopPropagation();
      goalDialog.open(row.dataset.goalId);
    });

    function update(next) {
      row.className = "board-goal-row board-goal-" + (next.column || "?");
      title.textContent = next.title || "(untitled)";
      column.textContent = GOAL_COLUMN_LABELS[next.column] || next.column || "?";
      failed.hidden = next.column !== "failed";
    }

    update(goal);
    return { key: goal.id, node: row, update };
  }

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
      setMessage(err.message, "error");
    }
    await refreshSystem();
  }

  // Per-feature stop: stops the feature's running goal loop. After the
  // stop lands the feature becomes movable again (goal 11 policy).
  async function stopFeature(featureId) {
    try {
      const result = await api.stopFeature(featureId);
      setMessage((result && result.message) || "Loop stop requested.");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // -- feature dialog ---------------------------------------------------------

  async function openFeature(featureId) {
    try {
      const feature = await api.getFeature(featureId);
      state.selectedFeature = featureId;
      state.editingFeature = false;
      // Reset the pipeline section state for the newly opened feature.
      pipeline.reset();
      renderFeatureDialog(feature);
      pipeline.setFeatureTab("goals");
      setMessage("");
      // The per-feature pipeline channel follows the feature dialog.
      attachStreams();
      // Load the rich pipeline payload (runs + steps + proposals).
      await pipeline.load(featureId, feature);
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function closeFeature() {
    state.selectedFeature = null;
    state.editingFeature = false;
    pipeline.reset();
    if (el.featureDialog) el.featureDialog.toggleAttribute("hidden", true);
    // Back to the board channel (the feature channel is gone).
    attachStreams();
  }

  function renderFeatureDialog(feature) {
    if (!el.featureDialog) return;
    el.featureDialog.toggleAttribute("hidden", false);
    el.featureDialogTitle.textContent = feature.title || "Feature";
    // The Stop button shows while the feature's loop is in flight.
    const inFlight = feature.status === "running"
      && state.system.running
      && state.system.currentFeatureId === feature.id;
    el.btnFeatureStop.toggleAttribute("hidden", !inFlight);
    renderFeatureDescription(feature);
    renderFeatureEditForm(feature);
    renderFeatureGoals(feature);
    pipeline.renderFeaturePipeline(feature);
    pipeline.loadFeatureHistory(feature.id);
  }

  // The full description under the title (the board card truncates it;
  // the dialog shows everything). Hidden when empty.
  function renderFeatureDescription(feature) {
    clear(el.featureDescription);
    const text = (feature.description || "").trim();
    if (!text) {
      el.featureDescription.toggleAttribute("hidden", true);
      return;
    }
    el.featureDescription.appendChild(
      textNode("board-feature-description-text", text));
    el.featureDescription.toggleAttribute("hidden", false);
  }

  function renderFeatureEditForm(feature) {
    el.featureEditForm.toggleAttribute("hidden", !state.editingFeature);
    el.featureEditTitle.value = feature.title || "";
    el.featureEditDescription.value = feature.description || "";
  }

  function toggleFeatureEdit() {
    if (!state.selectedFeature) return;
    state.editingFeature = !state.editingFeature;
    const feature = findFeature(state.selectedFeature);
    if (feature) renderFeatureEditForm(feature);
  }

  async function saveFeatureEdit() {
    if (!state.selectedFeature) return;
    const title = el.featureEditTitle.value.trim();
    if (!title) {
      setMessage("Feature title must not be empty.", "error");
      return;
    }
    try {
      await api.updateFeature(state.selectedFeature, {
        title,
        description: el.featureEditDescription.value,
      });
      state.editingFeature = false;
      el.featureDialogTitle.textContent = title;
      setMessage("");
      await refresh();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // The goal list inside the feature dialog: one row per goal with
  // per-goal actions (open the goal dialog, move). Keyed by goal id so
  // rows survive re-renders (the dialog re-renders on every refresh).
  function renderFeatureGoals(feature) {
    const cards = feature.cards || [];
    if (cards.length === 0) {
      clear(el.featureGoals);
      el.featureGoals.appendChild(textNode("board-history-empty",
        "No goals yet. Ask the chat bot to create some."));
      return;
    }
    renderList(el.featureGoals, cards, (goal) => goal.id,
      (goal) => buildFeatureGoalRow(goal));
  }

  // One dialog goal row: the nested-row content plus the Open/Move
  // buttons. Built once per goal id; `update` mutates it in place.
  function buildFeatureGoalRow(goal) {
    const row = document.createElement("div");
    row.className = "board-goal-row board-goal-" + (goal.column || "?");
    row.dataset.goalId = goal.id;
    const title = document.createElement("span");
    title.className = "board-goal-title";
    row.appendChild(title);
    const column = document.createElement("span");
    column.className = "board-goal-column";
    row.appendChild(column);
    const failed = document.createElement("span");
    failed.className = "board-goal-failed";
    failed.textContent = "\u2716 failed";
    row.appendChild(failed);
    // Open the goal dialog.
    const openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "board-goal-open";
    openButton.textContent = "Open";
    openButton.addEventListener("click", (event) => {
      event.stopPropagation();
      goalDialog.open(row.dataset.goalId);
    });
    row.appendChild(openButton);
    // Move: backlog-equivalent states only (backlog/todo); the server
    // is authoritative for the rest.
    const moveButton = document.createElement("button");
    moveButton.type = "button";
    moveButton.className = "board-goal-move";
    moveButton.textContent = "Move";
    moveButton.addEventListener("click", (event) => {
      event.stopPropagation();
      moveGoal(row.dataset.goalId, "todo");
    });
    row.appendChild(moveButton);

    function update(next) {
      row.className = "board-goal-row board-goal-" + (next.column || "?");
      title.textContent = next.title || "(untitled)";
      column.textContent = GOAL_COLUMN_LABELS[next.column] || next.column || "?";
      failed.hidden = next.column !== "failed";
      // The Move button exists only for backlog-equivalent states.
      moveButton.hidden = !(next.column === "backlog" || next.column === "todo");
    }

    update(goal);
    return { key: goal.id, node: row, update };
  }

  // Move a goal (card) to a column via the card move endpoint.
  async function moveGoal(cardId, column) {
    try {
      await api.moveCard(cardId, column);
      setMessage("");
      await refresh();
      if (state.selectedFeature) {
        const feature = await api.getFeature(state.selectedFeature);
        renderFeatureGoals(feature);
      }
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // -- feature dialog: pipeline section (goal 16) ---------------------------
  //
  // The pipeline section, its history tab and the tab switcher live in
  // board-pipeline.js (goal 59); board.js delegates through the
  // `pipeline` facade. What stays here is the shared duration
  // formatter (the goal dialog's iteration rail uses it too) and the
  // shared history-row builder (both dialogs use it).

  // "12s" / "1m 5s" / "2h 5m" from a duration in seconds. Shared by
  // the pipeline step meta line (board-pipeline.js) and the goal
  // dialog's iteration rail.
  function formatDurationSeconds(seconds) {
    const total = Math.round(seconds);
    if (total < 60) return total + "s";
    const minutes = Math.floor(total / 60);
    const rest = total % 60;
    if (minutes < 60) return minutes + "m " + rest + "s";
    const hours = Math.floor(minutes / 60);
    return hours + "h " + (minutes % 60) + "m";
  }

  // The shared history-row renderer, used by both the goal and the
  // feature dialog (feature history lives in the same card_history
  // table). `labels` picks the column-label map: goal columns vs
  // feature statuses. Renders date, from \u2192 to, reason, and appends
  // \u00b7 exit_status and \u00b7 error when present.
  function buildHistoryRow(row, labels) {
    const div = document.createElement("div");
    div.className = "board-history-row";
    const text = textNode("board-history-text", "");
    div.appendChild(text);

    function update(next) {
      const from = next.from_column
        ? labels[next.from_column] || next.from_column : "\u2014";
      const to = labels[next.to_column] || next.to_column;
      const reason = REASON_LABELS[next.reason] || next.reason || "?";
      let line = formatDate(next.created) + " \u2014 " + from
        + " \u2192 " + to + " (" + reason + ")";
      if (next.exit_status) line += " \u00b7 " + next.exit_status;
      if (next.error) line += " \u00b7 " + next.error;
      text.textContent = line;
    }

    update(row);
    return { key: row.id, node: div, update };
  }

  // -- SSE wiring ----------------------------------------------------------------

  function wireStream() {
    if (!stream) return;
    // Board channel: feature/card lifecycle and system status. The server
    // is authoritative — every event triggers a refresh so the board
    // always reflects the database, not the local mutation.
    stream.subscribe("board", (payload) => {
      const type = payload && payload.type;
      const data = payload && payload.data;
      if (type === "feature_deleted" && data
          && data.featureId === state.selectedFeature) {
        closeFeature();
      }
      if (type === "card_deleted" && data && data.cardId === state.selectedGoal) {
        goalDialog.close();
      }
      // Pipeline events mirrored on the board channel (goal 16): the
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
    // channel is per-card, so every event belongs to the selected goal;
    // dedupe by seq handles overlap with the paged replay.
    stream.subscribe("card_event", (event) => {
      if (!state.selectedGoal || !event) return;
      goalDialog.appendEvent(event);
      if (isRunningKind(event.kind)) setRunning(true);
      if (TERMINAL_KINDS.has(event.kind)) setRunning(false);
      // Keep the iteration rail current while the loop runs (goal 43):
      // an iteration boundary changes the table's rows.
      if (event.kind === "iteration_start"
          || event.kind === "iteration_end") {
        goalDialog.loadGoalIterations(state.selectedGoal);
      }
    });
    // Pipeline events (goal 16): the feature channel carries the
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
  // pipeline channel (goal 16) follows the feature dialog. Only one
  // channel can be open at a time, so the most specific selection wins;
  // board-level events are reconciled by the periodic refresh instead.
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
    el.goalThinking.toggleAttribute("hidden", !running);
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
      setMessage(err.message, "error");
      return;
    }
    // The selected feature may have been deleted elsewhere; drop it.
    if (state.selectedFeature && !findFeature(state.selectedFeature)) {
      closeFeature();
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
      // The periodic board refresh also keeps the iteration rail
      // current (goal 43), covering iteration boundaries the SSE
      // channel may have missed.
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
    // Feature dialog.
    el.btnFeatureClose.addEventListener("click", closeFeature);
    el.btnFeatureEdit.addEventListener("click", toggleFeatureEdit);
    el.btnSaveFeature.addEventListener("click", saveFeatureEdit);
    el.btnFeatureStop.addEventListener("click", () => {
      if (state.selectedFeature) stopFeature(state.selectedFeature);
    });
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
      setMessage(err.message, "error");
    }
  }

  return {
    refresh, renderBoard, openFeature, closeFeature,
    openGoal: goalDialog.open, closeGoal: goalDialog.close,
    moveFeature, moveGoal, startSystem, stopSystem, stopFeature, stopGoal,
    setFeatureTab: pipeline.setFeatureTab, setGoalTab: goalDialog.setGoalTab,
    state, wire, refreshSystem,
    // Exposed for tests and the live-update wiring (the pipeline
    // section lives in board-pipeline.js, goal 59).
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
