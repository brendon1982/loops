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
  const COLUMNS = ["draft", "running", "reviewing", "complete", "attention"];
  const COLUMN_LABELS = {
    draft: "Draft", running: "Running", reviewing: "Reviewing",
    complete: "Complete", attention: "Attention",
  };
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
    // The goal (card) whose dialog is open (id), or null.
    selectedGoal: null,
    // System status: the combined scheduler + coordinator state.
    system: {
      running: false,
      currentCardId: null,
      currentFeatureId: null,
      coordinatorRunning: false,
    },
    // Goal-dialog event state (replay/dedupe, per the old side pane).
    seenSeqs: new Set(),
    expandedSeqs: new Set(),
    lastSeq: 0,
    // Goal-dialog Events tab (goal 43): the full event list (kept so
    // selection changes re-render without a refetch), the goal DB's
    // iterations rows, and the selected iteration (null = "All").
    goalEvents: [],
    goalIterations: [],
    goalIterationSelection: null,
    editingGoal: false,
    goalTab: "goal",
    // Goal-tab state (goal 42): the card the tab was rendered from
    // (body/progress/prompt), the loaded tags/links/comments, and the
    // flag that tags/links/comments have been fetched for the open card.
    goalDetailCard: null,
    goalDetailTags: [],
    goalDetailLinks: [],
    goalDetailComments: [],
    goalDetailLoaded: false,
    editingFeature: false,
    featureTab: "goals",
    dragging: null,        // { id, from } while a drag is in flight
    // Pipeline section state (goal 16): the loaded pipeline payload,
    // per-step transcript state (loaded flag, dedupe by seq, expanded
    // seqs), and the expanded run ids.
    pipeline: null,        // the last /pipeline payload for the dialog
    pipelineSteps: {},     // stepId -> { loaded, seenSeqs, lastSeq }
    expandedRuns: new Set(),
  };

  // -- helpers -------------------------------------------------------------

  function findFeature(id) {
    for (const column of COLUMNS) {
      const feature = state.columns[column].find((f) => f.id === id);
      if (feature) return feature;
    }
    return null;
  }

  function truncate(text, max) {
    text = String(text || "").replace(/\s+/g, " ").trim();
    return text.length > max ? text.slice(0, max - 1) + "\u2026" : text;
  }

  function formatDate(epochSeconds) {
    if (!epochSeconds) return "";
    const date = new Date(epochSeconds * 1000);
    return date.toLocaleDateString() + " " + date.toLocaleTimeString();
  }

  function setMessage(text, severity) {
    el.boardMessage.textContent = text || "";
    el.boardMessage.classList.remove("error", "warning");
    if (severity === "error" || severity === "warning") {
      el.boardMessage.classList.add(severity);
    }
  }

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
      openGoal(row.dataset.goalId);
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
      state.pipeline = null;
      state.pipelineSteps = {};
      state.expandedRuns = new Set();
      renderFeatureDialog(feature);
      setFeatureTab("goals");
      setMessage("");
      // The per-feature pipeline channel follows the feature dialog.
      attachStreams();
      // Load the rich pipeline payload (runs + steps + proposals).
      try {
        state.pipeline = await api.featurePipeline(featureId);
      } catch (err) {
        // The summary payload (feature.pipeline) is the fallback.
        state.pipeline = feature.pipeline || { runs: [], proposals: [] };
      }
      if (state.selectedFeature === featureId) {
        renderFeaturePipeline(feature);
      }
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function closeFeature() {
    state.selectedFeature = null;
    state.editingFeature = false;
    state.pipeline = null;
    state.pipelineSteps = {};
    state.expandedRuns = new Set();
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
    renderFeaturePipeline(feature);
    loadFeatureHistory(feature.id);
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
      openGoal(row.dataset.goalId);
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
  // The rich pipeline view: rounds (newest first) with per-step
  // feedback and expandable chat-style transcripts, the proposals
  // (with links to materialized goals), and the attention state with
  // its resolve affordance. Data comes from the dedicated
  // ``/pipeline`` endpoint (runs carry their steps and proposals);
  // live updates ride the ``feature-<id>`` SSE channel and append
  // without a full re-render (dedupe by seq, the goal-events
  // discipline).

  // Outcome summaries: "2 findings \u2192 2 goals" / "clean" / the raw
  // failure text. The proposal count comes from the run's proposals.
  function outcomeSummary(run) {
    const outcome = run.outcome || "";
    if (outcome === "clean") return "clean";
    if (outcome === "findings") {
      const count = (run.proposals || []).length;
      return count + (count === 1 ? " finding \u2192 1 goal"
        : " findings \u2192 " + count + " goals");
    }
    if (outcome === "cap") return "round cap exceeded";
    return outcome || "\u2014";
  }

  // "12s" / "1m 5s" / "2h 5m" from a duration in seconds. Shared by
  // the pipeline step meta line and the goal dialog's iteration rail.
  function formatDurationSeconds(seconds) {
    const total = Math.round(seconds);
    if (total < 60) return total + "s";
    const minutes = Math.floor(total / 60);
    const rest = total % 60;
    if (minutes < 60) return minutes + "m " + rest + "s";
    const hours = Math.floor(minutes / 60);
    return hours + "h " + (minutes % 60) + "m";
  }

  // "12s" / "1m 5s" from the step's started/finished timestamps.
  function formatDuration(started, finished) {
    if (!started || !finished) return "";
    return formatDurationSeconds(Math.max(0, finished - started));
  }

  // One step's meta line: name, status, duration, tokens/steps, error.
  function stepMetaText(step) {
    const parts = [step.name || "step"];
    parts.push(step.status || "?");
    const duration = formatDuration(step.started, step.finished);
    if (duration) parts.push(duration);
    if (step.tokens) parts.push(step.tokens + " tokens");
    if (step.steps) parts.push(step.steps + " steps");
    if (step.error) parts.push("\u2716 " + step.error);
    return parts.join(" \u00b7 ");
  }

  // The attention state: why the feature needs attention (the
  // coordinator's explanatory note in the description) plus the
  // resolve affordance (move the feature back to running).
  function buildAttentionBlock(feature) {
    const div = document.createElement("div");
    div.className = "board-pipeline-attention";
    const failed = (feature.cards || [])
      .filter((card) => card.column === "failed");
    let why = "";
    if (feature.status === "attention") {
      why = "The feature needs attention.";
      const note = attentionNote(feature);
      if (note) why += " " + note;
    } else if (failed.length > 0) {
      why = failed.length + (failed.length === 1
        ? " goal failed" : " goals failed") + ": "
        + failed.map((card) => card.title || "(untitled)").join(", ")
        + ". Resolve the failed goal(s) to clear the flag.";
    }
    if (why) {
      div.appendChild(textNode("board-pipeline-attention-why", "\u26a0 " + why));
    }
    if (feature.status === "attention") {
      const resolve = document.createElement("button");
      resolve.type = "button";
      resolve.className = "board-pipeline-resolve";
      resolve.textContent = "Resolve";
      resolve.addEventListener("click", () => {
        resolveAttention(feature.id);
      });
      div.appendChild(resolve);
    }
    return div;
  }

  // The coordinator's explanatory note ("[attention] ..." appended to
  // the feature's description by the coordinator).
  function attentionNote(feature) {
    const description = feature.description || "";
    const index = description.indexOf("[attention]");
    if (index === -1) return "";
    return description.slice(index + "[attention]".length).trim();
  }

  // The resolve affordance: move the feature back to running (the
  // server is authoritative; the flag clears automatically once no
  // failed cards remain).
  async function resolveAttention(featureId) {
    try {
      await api.moveFeature(featureId, "running");
      setMessage("");
      await refresh();
      if (state.selectedFeature === featureId) {
        const feature = await api.getFeature(featureId);
        renderFeatureDialog(feature);
      }
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Full render of the pipeline section from the /pipeline payload.
  function renderFeaturePipeline(feature) {
    el.featurePipeline.innerHTML = "";
    if (feature.needs_attention || feature.status === "attention") {
      el.featurePipeline.appendChild(buildAttentionBlock(feature));
    }
    const pipeline = state.pipeline || {};
    const runs = pipeline.runs || [];
    if (runs.length === 0) {
      el.featurePipeline.appendChild(textNode("board-history-empty",
        "No pipeline runs yet."));
      return;
    }
    for (const run of runs) {
      el.featurePipeline.appendChild(buildPipelineRun(feature, run));
    }
  }

  // One round: the header line (round, status, outcome summary) and,
  // when expanded, the steps and the run's proposals.
  function buildPipelineRun(feature, run) {
    const div = document.createElement("div");
    div.className = "board-pipeline-run";
    div.dataset.runId = String(run.id);
    const line = document.createElement("button");
    line.type = "button";
    line.className = "board-pipeline-run-line";
    line.textContent = "Round " + (run.round || 0) + " \u2014 "
      + (run.status || "?") + " \u00b7 " + outcomeSummary(run);
    const body = document.createElement("div");
    body.className = "board-pipeline-run-body";
    const expanded = state.expandedRuns.has(run.id);
    body.hidden = !expanded;
    line.setAttribute("aria-expanded", expanded ? "true" : "false");
    // The steps and proposals are built once and kept in the body;
    // expanding only toggles visibility (the transcript inside each
    // step still loads lazily on first expand).
    for (const step of run.steps || []) {
      body.appendChild(buildPipelineStep(feature, run, step));
    }
    for (const proposal of run.proposals || []) {
      body.appendChild(buildProposalRow(feature, proposal));
    }
    line.addEventListener("click", () => {
      body.hidden = !body.hidden;
      line.setAttribute("aria-expanded", body.hidden ? "false" : "true");
      if (body.hidden) state.expandedRuns.delete(run.id);
      else state.expandedRuns.add(run.id);
    });
    div.appendChild(line);
    div.appendChild(body);
    return div;
  }

  // One step: the meta line and the expandable transcript container.
  // The transcript loads lazily on first expand (the paged endpoint).
  function buildPipelineStep(feature, run, step) {
    const div = document.createElement("div");
    div.className = "board-pipeline-step";
    div.dataset.stepId = String(step.id);
    const line = document.createElement("button");
    line.type = "button";
    line.className = "board-pipeline-step-line";
    line.textContent = stepMetaText(step);
    const transcript = document.createElement("div");
    transcript.className = "board-pipeline-transcript";
    transcript.hidden = true;
    line.setAttribute("aria-expanded", "false");
    line.addEventListener("click", () => {
      transcript.hidden = !transcript.hidden;
      line.setAttribute("aria-expanded", transcript.hidden ? "false" : "true");
      if (!transcript.hidden) loadStepTranscript(feature.id, run.id, step.id);
    });
    div.appendChild(line);
    div.appendChild(transcript);
    return div;
  }

  // One proposal row: title, rationale, status; materialized proposals
  // link to the goal dialog.
  function buildProposalRow(feature, proposal) {
    const div = document.createElement("div");
    div.className = "board-pipeline-proposal";
    div.dataset.proposalId = String(proposal.id);
    const title = document.createElement("div");
    title.className = "board-pipeline-proposal-title";
    title.textContent = proposal.title || "(untitled)";
    div.appendChild(title);
    if (proposal.rationale) {
      div.appendChild(textNode("board-pipeline-proposal-rationale",
        proposal.rationale));
    }
    const status = document.createElement("div");
    status.className = "board-pipeline-proposal-status";
    status.textContent = proposal.status || "proposed";
    div.appendChild(status);
    if (proposal.status === "materialized" && proposal.materialized_card_id) {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "board-pipeline-proposal-open";
      open.textContent = "Open goal";
      open.addEventListener("click", (event) => {
        event.stopPropagation();
        openGoal(proposal.materialized_card_id);
      });
      div.appendChild(open);
    }
    return div;
  }

  // Load (once) and render one step's transcript into its container.
  async function loadStepTranscript(featureId, runId, stepId) {
    const key = String(stepId);
    const stepState = state.pipelineSteps[key]
      || (state.pipelineSteps[key] = {
        loaded: false, seenSeqs: new Set(), lastSeq: 0,
      });
    if (stepState.loaded) return;
    stepState.loaded = true;
    const container = findStepTranscript(stepId);
    if (!container) return;
    try {
      const data = await api.pipelineStepEvents(featureId, runId, stepId, 0);
      for (const event of data.events || []) {
        appendPipelineEvent(container, stepState, event);
      }
      if (!container.children.length) {
        container.appendChild(textNode("board-history-empty",
          "No events recorded."));
      }
    } catch (err) {
      container.appendChild(textNode("board-history-empty", err.message));
    }
  }

  // Find a step's transcript container in the rendered section.
  function findStepTranscript(stepId) {
    const step = el.featurePipeline.querySelector(
      '[data-step-id="' + stepId + '"]');
    if (!step) return null;
    return step.children.find((c) => c.hasClass("board-pipeline-transcript"))
      || null;
  }

  // Append one pipeline event to a transcript, deduped by seq (the SSE
  // channel and the paged replay can overlap).
  function appendPipelineEvent(container, stepState, event) {
    if (event.seq !== undefined) {
      if (stepState.seenSeqs.has(event.seq)) return;
      stepState.seenSeqs.add(event.seq);
      if (event.seq > stepState.lastSeq) stepState.lastSeq = event.seq;
    }
    const div = buildEventNode(event);
    if (!div) return;
    // Drop the "No events recorded." placeholder when real events land.
    const placeholder = container.children.find(
      (c) => c.hasClass("board-history-empty"));
    if (placeholder && container.children.length === 1) {
      container.innerHTML = "";
    }
    container.appendChild(div);
  }

  // -- live pipeline updates (goal 16) ---------------------------------------
  //
  // The ``feature-<id>`` channel carries the pipeline run/step/proposal
  // events. Run/step status changes update the rendered rows in place;
  // new transcript events append to an expanded transcript (dedupe by
  // seq). Anything the dialog cannot reconcile in place triggers a
  // reload of the pipeline payload.

  function onPipelineEvent(eventType, payload) {
    if (!state.selectedFeature || !payload) return;
    if (payload.featureId && payload.featureId !== state.selectedFeature) {
      return;
    }
    switch (eventType) {
      case "pipeline_run_started":
        // A new round: reload so the run (with its steps) renders.
        reloadPipeline(state.selectedFeature);
        break;
      case "pipeline_run_finished":
        updateRunLine(payload);
        break;
      case "pipeline_step_finished":
        updateStepLine(payload);
        break;
      case "proposal_materialized":
        updateProposalStatus(payload);
        break;
      default:
        break;
    }
  }

  // Reload the pipeline payload and re-render the section.
  async function reloadPipeline(featureId) {
    try {
      state.pipeline = await api.featurePipeline(featureId);
      if (state.selectedFeature === featureId
          && state.featureTab === "pipeline") {
        const feature = findFeature(featureId);
        if (feature) renderFeaturePipeline(feature);
      }
    } catch (err) {
      // Keep the last known payload; the next refresh reconciles.
    }
  }

  function updateRunLine(payload) {
    const run = ((state.pipeline || {}).runs || [])
      .find((r) => r.id === payload.runId);
    if (run) {
      run.status = payload.status;
      run.outcome = payload.outcome;
    }
    const div = el.featurePipeline.querySelector(
      '[data-run-id="' + payload.runId + '"]');
    if (!div) return;
    const line = div.children.find((c) => c.hasClass("board-pipeline-run-line"));
    if (line) {
      line.textContent = "Round " + ((run && run.round) || 0) + " \u2014 "
        + (payload.status || "?") + " \u00b7 " + outcomeSummary(run || {});
    }
  }

  function updateStepLine(payload) {
    const div = el.featurePipeline.querySelector(
      '[data-step-id="' + payload.stepId + '"]');
    if (!div) return;
    const line = div.children.find(
      (c) => c.hasClass("board-pipeline-step-line"));
    if (!line) return;
    const parts = [payload.name || "step", payload.status || "?"];
    if (payload.error) parts.push("\u2716 " + payload.error);
    line.textContent = parts.join(" \u00b7 ");
  }

  function updateProposalStatus(payload) {
    const div = el.featurePipeline.querySelector(
      '[data-proposal-id="' + payload.proposalId + '"]');
    if (!div) return;
    const status = div.children.find(
      (c) => c.hasClass("board-pipeline-proposal-status"));
    if (status) status.textContent = "materialized";
    if (!div.children.find(
        (c) => c.hasClass("board-pipeline-proposal-open"))) {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "board-pipeline-proposal-open";
      open.textContent = "Open goal";
      open.addEventListener("click", (event) => {
        event.stopPropagation();
        openGoal(payload.cardId);
      });
      div.appendChild(open);
    }
  }

  // Append a live transcript event to every expanded transcript whose
  // step matches the event's step id (the event carries no feature id,
  // so the rendered transcripts are the filter).
  function onPipelineEventRow(event) {
    if (!state.selectedFeature || !event || event.stepId === undefined) {
      return;
    }
    const stepState = state.pipelineSteps[String(event.stepId)];
    if (!stepState || !stepState.loaded) return;
    const container = findStepTranscript(event.stepId);
    if (!container || container.hidden) return;
    appendPipelineEvent(container, stepState, event);
  }

  async function loadFeatureHistory(featureId) {
    try {
      const data = await api.featureHistory(featureId);
      renderFeatureHistory(data.history || []);
    } catch (err) {
      clear(el.featureHistory);
      el.featureHistory.appendChild(textNode("board-history-empty",
        err.message));
    }
  }

  // Keyed by history row id: rows survive re-renders like every other
  // board list.
  function renderFeatureHistory(rows) {
    if (!rows || rows.length === 0) {
      clear(el.featureHistory);
      el.featureHistory.appendChild(textNode("board-history-empty",
        "No history yet."));
      return;
    }
    renderList(el.featureHistory, rows, (row) => row.id,
      (row) => buildHistoryRow(row, COLUMN_LABELS));
  }

  function setFeatureTab(tab) {
    state.featureTab = tab === "pipeline" ? "pipeline"
      : tab === "history" ? "history" : "goals";
    el.featureTabGoals.classList.toggle("active", state.featureTab === "goals");
    el.featureTabPipeline.classList.toggle("active", state.featureTab === "pipeline");
    el.featureTabHistory.classList.toggle("active", state.featureTab === "history");
    el.featureGoals.toggleAttribute("hidden", state.featureTab !== "goals");
    el.featurePipeline.toggleAttribute("hidden", state.featureTab !== "pipeline");
    el.featureHistory.toggleAttribute("hidden", state.featureTab !== "history");
  }

  // -- goal dialog: events ---------------------------------------------------

  // Append one goal event to the dialog thread, skipping seqs already
  // seen (the SSE channel and the paged replay can overlap). The event
  // always joins the cached list; it is only added to the DOM when it
  // matches the selected iteration, so switching selection re-renders
  // without a refetch.
  function appendEvent(event) {
    if (event.seq !== undefined) {
      if (state.seenSeqs.has(event.seq)) return;
      state.seenSeqs.add(event.seq);
      if (event.seq > state.lastSeq) state.lastSeq = event.seq;
    }
    state.goalEvents.push(event);
    if (!eventMatchesSelection(event)) return;
    const div = buildEventNode(event);
    if (!div) return;
    const stick = isAtBottom(el.goalEvents);
    el.goalEvents.appendChild(div);
    if (stick) scrollBottom(el.goalEvents);
  }

  function isAtBottom(node) {
    return node.scrollHeight - node.scrollTop - node.clientHeight <= 40;
  }

  function scrollBottom(node) {
    node.scrollTop = node.scrollHeight;
  }

  // Build one event bubble. Returns null for kinds with nothing to show
  // (e.g. the system prompt is available in the goal text, not the thread).
  // Tool-call bubbles are returned bare (they carry their own wrapper);
  // every other kind is wrapped in a labelled, kind-styled node.
  function buildEventNode(event) {
    const kind = event.kind;
    const payload = event.payload || {};
    switch (kind) {
      case "model_message": {
        if (!payload.content && !(payload.tool_calls || []).length) return null;
        const wrapper = buildEventWrapper(event, "model_message");
        if (payload.content) {
          wrapper.appendChild(textNode("board-event-body", payload.content));
        }
        for (const call of payload.tool_calls || []) {
          wrapper.appendChild(buildToolCallBubble(event, call));
        }
        return wrapper;
      }
      case "tool_call":
        return buildToolCallBubble(event, {
          name: payload.name, arguments: payload.arguments,
          command: payload.command,
        });
      case "tool_result": {
        const summary = "\u2713 " + truncate(payload.name || "tool", 60)
          + (payload.exit_code !== undefined && payload.exit_code !== null
            ? " \u2192 exit " + payload.exit_code : "");
        return buildCollapsible(event, summary, String(payload.result || ""));
      }
      case "duplicate_warning": {
        const wrapper = buildEventWrapper(event, "warning");
        wrapper.appendChild(textNode("board-event-body",
          "Repeated tool call: " + (payload.command || "unknown")
          + " (\u00d7" + (payload.count || 1) + ")"));
        return wrapper;
      }
      case "duplicate_blocked":
      case "stuck": {
        const wrapper = buildEventWrapper(event, "error");
        wrapper.appendChild(textNode("board-event-body",
          (kind === "stuck" ? "Stuck on: " : "Duplicate tool call blocked: ")
          + (payload.command || "unknown")));
        return wrapper;
      }
      case "complete": {
        const wrapper = buildEventWrapper(event, "ok");
        wrapper.appendChild(textNode("board-event-body",
          "Complete. " + (payload.content || "")));
        return wrapper;
      }
      case "blocked": {
        const wrapper = buildEventWrapper(event, "error");
        wrapper.appendChild(textNode("board-event-body",
          "Blocked. " + (payload.content || payload.reason || "")));
        return wrapper;
      }
      case "error": {
        const wrapper = buildEventWrapper(event, "error");
        wrapper.appendChild(textNode("board-event-body",
          payload.error || "The loop failed."));
        return wrapper;
      }
      case "iteration_start": {
        const wrapper = buildEventWrapper(event, "note");
        wrapper.appendChild(textNode("board-event-body",
          "Iteration " + (event.iteration || 0) + " started"
          + (payload.model ? " (" + payload.model + ")" : "") + "."));
        return wrapper;
      }
      case "iteration_end": {
        const wrapper = buildEventWrapper(event, "note");
        wrapper.appendChild(textNode("board-event-body",
          "Iteration " + (event.iteration || 0) + " ended ("
          + (payload.status || "?") + ")."));
        return wrapper;
      }
      case "progress_phase":
      case "reflection":
      case "no_action":
      case "empty_response":
      case "truncated_tool_call":
      case "truncated_tool_call_gave_up":
      case "complete_ignored":
      case "blocked_ignored":
      case "step_limit":
      case "max_iterations":
      case "stopped": {
        const wrapper = buildEventWrapper(event, "note");
        wrapper.appendChild(textNode("board-event-body", noteText(kind, payload)));
        return wrapper;
      }
      default:
        // system_prompt and anything unknown: nothing to render inline.
        return null;
    }
  }

  // A labelled, kind-styled wrapper for non-collapsible events.
  // `style` is the severity class suffix (model_message, warning, error,
  // ok, note); the raw kind is kept as a class too for CSS hooks.
  function buildEventWrapper(event, style) {
    const wrapper = document.createElement("div");
    wrapper.className = "board-event board-event-" + event.kind
      + " board-event-" + style;
    const label = document.createElement("div");
    label.className = "board-event-label";
    label.textContent = "iter " + (event.iteration || 0)
      + (event.step ? " \u00b7 step " + event.step : "");
    wrapper.appendChild(label);
    return wrapper;
  }

  function noteText(kind, payload) {
    switch (kind) {
      case "progress_phase":
        return "Progress phase: updating PROGRESS.md.";
      case "reflection":
        return "Reflecting on blocked command: " + (payload.command || "");
      case "no_action":
        return "No action taken.";
      case "empty_response":
        return "The model returned an empty response.";
      case "truncated_tool_call":
        return "Truncated tool call; retrying.";
      case "truncated_tool_call_gave_up":
        return "Truncated tool call gave up.";
      case "complete_ignored":
        return "Complete marker ignored (not the final step).";
      case "blocked_ignored":
        return "Blocked marker ignored (not the final step).";
      case "step_limit":
        return "Step limit reached.";
      case "max_iterations":
        return "Maximum iterations reached.";
      case "stopped":
        return "Loop stopped (" + (payload.reason || "cancel requested") + ").";
      default:
        return kind;
    }
  }

  function textNode(className, text) {
    const node = document.createElement("pre");
    node.className = className;
    node.textContent = text;
    return node;
  }

  // A collapsed tool-call bubble: one summary line, full payload on
  // expand. Expansion state is tracked per event seq so a full re-render
  // (reconnect refetch) restores what the user had open.
  function buildToolCallBubble(event, call) {
    const name = call.name || "tool";
    let args = call.arguments;
    if (typeof args === "string") {
      try { args = JSON.parse(args); } catch (err) { /* keep raw */ }
    }
    let hint = "";
    if (typeof call.command === "string") hint = call.command;
    else if (args && typeof args === "object") {
      for (const key of ["path", "file_path", "filename"]) {
        if (typeof args[key] === "string") { hint = args[key]; break; }
      }
      if (!hint) {
        try { hint = JSON.stringify(args); } catch (err) { hint = ""; }
      }
    }
    const summary = "\ud83d\udd27 " + name + (hint ? " \u2014 " + truncate(hint, 120) : "");
    let detail;
    try {
      detail = "tool_call: " + name + "\n"
        + (typeof args === "string" ? args : JSON.stringify(args, null, 2));
    } catch (err) {
      detail = "tool_call: " + name;
    }
    return buildCollapsible(event, summary, detail);
  }

  function buildCollapsible(event, summaryText, detailText) {
    const expanded = event.seq !== undefined
      && state.expandedSeqs.has(event.seq);
    const div = document.createElement("div");
    div.className = "board-event board-event-collapsible";
    const label = document.createElement("div");
    label.className = "board-event-label";
    label.textContent = "iter " + (event.iteration || 0)
      + (event.step ? " \u00b7 step " + event.step : "");
    div.appendChild(label);
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "board-event-summary";
    toggle.textContent = summaryText;
    const body = document.createElement("pre");
    body.className = "board-event-body board-event-detail";
    body.textContent = detailText;
    body.hidden = !expanded;
    const expand = () => {
      body.hidden = !body.hidden;
      toggle.setAttribute("aria-expanded", body.hidden ? "false" : "true");
      if (event.seq !== undefined) {
        if (body.hidden) state.expandedSeqs.delete(event.seq);
        else state.expandedSeqs.add(event.seq);
      }
    };
    toggle.addEventListener("click", expand);
    div.addEventListener("click", (e) => {
      if (e.target === toggle) return;
      expand();
    });
    toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
    div.appendChild(toggle);
    div.appendChild(body);
    return div;
  }

  // Full re-render of the events thread (open goal, reconnect refetch).
  // The full list is kept in state so the iteration rail's selection
  // can re-render from cache; only the selected iteration's rows are
  // in the DOM.
  function renderEvents(events) {
    state.goalEvents = (events || []).slice();
    state.seenSeqs.clear();
    state.lastSeq = 0;
    // Seed the dedupe set with the replayed seqs: the SSE channel and
    // the paged replay can overlap, and a replayed seq must not be
    // appended a second time when it arrives live.
    for (const event of state.goalEvents) {
      if (event.seq === undefined) continue;
      state.seenSeqs.add(event.seq);
      if (event.seq > state.lastSeq) state.lastSeq = event.seq;
    }
    renderFilteredEvents();
  }

  // Re-render the events thread from the cached list, filtered to the
  // selected iteration (null = "All"). Expansion state is seq-keyed
  // (state.expandedSeqs), so it survives the re-render as-is.
  function renderFilteredEvents() {
    el.goalEvents.innerHTML = "";
    for (const event of state.goalEvents) {
      if (!eventMatchesSelection(event)) continue;
      const div = buildEventNode(event);
      if (div) el.goalEvents.appendChild(div);
    }
    scrollBottom(el.goalEvents);
  }

  function eventMatchesSelection(event) {
    return state.goalIterationSelection === null
      || (event.iteration || 0) === state.goalIterationSelection;
  }

  // -- goal dialog: the iteration rail (goal 43) ------------------------------
  //
  // A slim horizontal list above the events thread: an "All" entry plus
  // one entry per iteration from the goal DB's iterations table
  // (GET /api/board/cards/<id>/iterations). Each entry shows the
  // iteration number, status (NULL while running renders as
  // "running"), duration (finished - started) and step count. Tokens
  // are never rendered (the column is always NULL). Selecting an entry
  // filters the rendered stream client-side; the default selection is
  // the latest iteration (mirroring the Runs view's auto-open).

  function renderIterationRail() {
    clear(el.goalEventsRail);
    const iterations = state.goalIterations;
    if (!iterations.length) {
      el.goalEventsRail.hidden = true;
      return;
    }
    el.goalEventsRail.hidden = false;
    const selection = state.goalIterationSelection;
    const entries = [{ number: null }].concat(iterations);
    for (const entry of entries) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "board-iter-entry";
      button.classList.toggle("selected",
        entry.number === selection);
      button.textContent = entry.number === null
        ? "All" : iterationEntryText(entry);
      button.addEventListener("click", () => {
        selectGoalIteration(entry.number);
      });
      el.goalEventsRail.appendChild(button);
    }
  }

  function iterationEntryText(entry) {
    const status = entry.status || "running";
    const parts = ["iter " + entry.number, status];
    const duration = iterationDuration(entry);
    if (duration !== null) parts.push(formatDurationSeconds(duration));
    parts.push((entry.steps || 0) + " steps");
    return parts.join(" \u00b7 ");
  }

  function iterationDuration(entry) {
    if (entry.started == null || entry.finished == null) return null;
    return Math.max(0, entry.finished - entry.started);
  }

  function selectGoalIteration(number) {
    state.goalIterationSelection = number;
    renderIterationRail();
    renderFilteredEvents();
  }

  // Fetch the goal DB's iterations rows and refresh the rail. The
  // selection is preserved when it still exists; otherwise it falls
  // back to the latest iteration (or "All" when there are none).
  async function loadGoalIterations(cardId) {
    try {
      const data = await api.cardIterations(cardId);
      if (state.selectedGoal !== cardId) return;
      state.goalIterations = data.iterations || [];
      const numbers = state.goalIterations.map((it) => it.number);
      const previous = state.goalIterationSelection;
      if (previous !== null
          && numbers.indexOf(previous) === -1) {
        state.goalIterationSelection = null;
      }
      if (state.goalIterationSelection === null && numbers.length) {
        // Default selection: the latest iteration (mirrors the Runs
        // view's auto-open).
        state.goalIterationSelection = numbers[numbers.length - 1];
      }
      renderIterationRail();
      if (state.goalIterationSelection !== previous) {
        renderFilteredEvents();
      }
    } catch (err) {
      if (state.selectedGoal !== cardId) return;
      state.goalIterations = [];
      renderIterationRail();
    }
  }

  // -- goal dialog: history --------------------------------------------------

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

  function renderHistory(rows) {
    if (!rows || rows.length === 0) {
      clear(el.goalHistory);
      el.goalHistory.appendChild(textNode("board-history-empty",
        "No history yet."));
      return;
    }
    renderList(el.goalHistory, rows, (row) => row.id,
      (row) => buildHistoryRow(row, GOAL_COLUMN_LABELS));
  }

  async function loadHistory(cardId) {
    try {
      const data = await api.cardHistory(cardId);
      renderHistory(data.history || []);
    } catch (err) {
      el.goalHistory.innerHTML = "";
      el.goalHistory.appendChild(textNode("board-history-empty",
        err.message));
    }
  }

  function setGoalTab(tab) {
    state.goalTab = tab === "history" ? "history"
      : (tab === "goal" ? "goal" : "events");
    el.goalTabGoal.classList.toggle("active", state.goalTab === "goal");
    el.goalTabEvents.classList.toggle("active", state.goalTab === "events");
    el.goalTabHistory.classList.toggle("active", state.goalTab === "history");
    el.goalDetail.toggleAttribute("hidden", state.goalTab !== "goal");
    el.goalEventsWrap.toggleAttribute("hidden", state.goalTab !== "events");
    el.goalHistory.toggleAttribute("hidden", state.goalTab !== "history");
    if (state.goalTab === "history" && state.selectedGoal) {
      loadHistory(state.selectedGoal);
    }
    if (state.goalTab === "goal" && state.selectedGoal) {
      loadGoalDetailExtras(state.selectedGoal);
    }
  }

  // -- goal dialog: the "Goal" tab (goal 42) ----------------------------------
  //
  // Six blocks, top to bottom: body, latest progress, the system prompt
  // (collapsed), tags, links and comments. Body/progress/prompt render
  // from the card object openGoal already fetched; tags/links/comments
  // load lazily on first activation of the tab (and are refetched after
  // a tag/comment mutation).

  function renderGoalDetail() {
    const card = state.goalDetailCard;
    if (!card) return;
    renderGoalBody(card);
    renderGoalProgress(card);
    renderGoalPrompt(card);
    renderGoalTags();
    renderGoalLinks();
    renderGoalComments();
  }

  // Block 1: the full goal breakdown, read-only, for every column.
  function renderGoalBody(card) {
    clear(el.goalDetailBody);
    const body = (card.goal && card.goal.body) || "";
    if (!body.trim()) {
      el.goalDetailBody.appendChild(textNode("board-goal-empty",
        "No goal breakdown recorded."));
      return;
    }
    el.goalDetailBody.appendChild(textNode("board-goal-body-text", body));
  }

  // Block 2: the latest progress record (the store keeps one row).
  function renderGoalProgress(card) {
    clear(el.goalDetailProgress);
    const progress = card.progress || {};
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Latest progress";
    el.goalDetailProgress.appendChild(heading);
    if (!progress.text || !progress.text.trim()) {
      el.goalDetailProgress.appendChild(textNode("board-goal-empty",
        "No progress recorded yet."));
      return;
    }
    el.goalDetailProgress.appendChild(
      textNode("board-goal-progress-text", progress.text));
    if (progress.updated) {
      el.goalDetailProgress.appendChild(textNode("board-goal-progress-updated",
        "Updated " + formatDate(progress.updated)));
    }
  }

  // Block 3: the system prompt, collapsed by default (a <details>).
  function renderGoalPrompt(card) {
    const prompt = (card.goal && card.goal.prompt) || "";
    el.goalDetailPrompt.removeAttribute("open");
    el.goalDetailPromptText.textContent = prompt
      || "No system prompt recorded.";
  }

  // Block 4: tag chips. Backlog cards get inline editing (add via a
  // small input, remove via a per-chip button); other columns are
  // read-only.
  function renderGoalTags() {
    clear(el.goalDetailTags);
    const card = state.goalDetailCard;
    if (!card) return;
    const editable = card.column === "backlog";
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Tags";
    el.goalDetailTags.appendChild(heading);
    const row = document.createElement("div");
    row.className = "board-goal-tag-row";
    const tags = state.goalDetailTags || [];
    if (tags.length === 0) {
      row.appendChild(textNode("board-goal-empty", "No tags."));
    }
    for (const tag of tags) {
      const chip = document.createElement("span");
      chip.className = "board-goal-tag-chip";
      chip.appendChild(document.createTextNode(tag));
      if (editable) {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "board-goal-tag-remove";
        remove.textContent = "\u00d7";
        remove.setAttribute("aria-label", "Remove tag " + tag);
        remove.addEventListener("click", () => removeGoalTag(tag));
        chip.appendChild(remove);
      }
      row.appendChild(chip);
    }
    if (editable) {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "board-goal-tag-input";
      input.placeholder = "Add tag";
      const add = () => addGoalTag(input.value);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          add();
        }
      });
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Add";
      button.addEventListener("click", add);
      row.appendChild(input);
      row.appendChild(button);
    }
    el.goalDetailTags.appendChild(row);
  }

  async function addGoalTag(name) {
    const trimmed = String(name || "").trim();
    if (!trimmed || !state.selectedGoal) return;
    try {
      const result = await api.updateCardTags(state.selectedGoal, [trimmed]);
      state.goalDetailTags = result.tags || [];
      renderGoalTags();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  async function removeGoalTag(name) {
    if (!state.selectedGoal) return;
    try {
      const result = await api.updateCardTags(state.selectedGoal, null, [name]);
      state.goalDetailTags = result.tags || [];
      renderGoalTags();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Block 5: link rows, labelled by kind, opening the linked goal's
  // dialog on click. Read-only (no create/remove UI).
  const LINK_KIND_LABELS = {
    depends_on: "depends on", blocks: "blocks", related_to: "linked to",
  };

  function renderGoalLinks() {
    clear(el.goalDetailLinks);
    const links = state.goalDetailLinks || [];
    if (links.length === 0) return;
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Links";
    el.goalDetailLinks.appendChild(heading);
    for (const link of links) {
      const other = link.card;
      const otherId = typeof other === "string" ? other : (other && other.id);
      const otherTitle = typeof other === "string" ? other : (other && other.title);
      const label = LINK_KIND_LABELS[link.kind] || link.kind || "linked to";
      const row = document.createElement("div");
      row.className = "board-goal-link-row";
      row.dataset.linkCardId = otherId || "";
      row.appendChild(textNode("board-goal-link-text",
        label + " \u2192 " + (otherTitle || otherId || "?")));
      if (otherId) {
        row.addEventListener("click", () => openGoal(otherId));
      } else {
        row.classList.add("board-goal-link-dead");
      }
      el.goalDetailLinks.appendChild(row);
    }
  }

  // Block 6: the comment thread (oldest first) plus an add-comment box.
  // Comments are annotations, not edits: allowed in every column.
  function renderGoalComments() {
    clear(el.goalDetailComments);
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Comments";
    el.goalDetailComments.appendChild(heading);
    const comments = state.goalDetailComments || [];
    if (comments.length === 0) {
      el.goalDetailComments.appendChild(textNode("board-goal-empty",
        "No comments yet."));
    }
    for (const comment of comments) {
      const row = document.createElement("div");
      row.className = "board-goal-comment";
      const meta = document.createElement("div");
      meta.className = "board-goal-comment-meta";
      meta.textContent = (comment.author || "?") + " \u00b7 "
        + formatDate(comment.created);
      row.appendChild(meta);
      row.appendChild(textNode("board-goal-comment-text", comment.text || ""));
      el.goalDetailComments.appendChild(row);
    }
    const box = document.createElement("div");
    box.className = "board-goal-comment-box";
    const textarea = document.createElement("textarea");
    textarea.rows = 2;
    textarea.placeholder = "Add a comment\u2026";
    const submit = document.createElement("button");
    submit.type = "button";
    submit.textContent = "Add comment";
    submit.addEventListener("click", () => addGoalComment(textarea));
    box.appendChild(textarea);
    box.appendChild(submit);
    el.goalDetailComments.appendChild(box);
  }

  async function addGoalComment(textarea) {
    const text = String(textarea.value || "").trim();
    if (!text || !state.selectedGoal) return;
    try {
      await api.addCardComment(state.selectedGoal, text);
      textarea.value = "";
      await loadGoalDetailComments(state.selectedGoal);
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Lazy load of the tags/links/comments blocks on first activation of
  // the Goal tab (and after mutations, which call the loaders directly).
  async function loadGoalDetailExtras(cardId) {
    if (state.goalDetailLoaded && state.goalDetailCard
        && state.goalDetailCard.id === cardId) {
      return;
    }
    state.goalDetailLoaded = true;
    await Promise.all([
      loadGoalDetailTags(cardId),
      loadGoalDetailLinks(cardId),
      loadGoalDetailComments(cardId),
    ]);
  }

  async function loadGoalDetailTags(cardId) {
    try {
      const data = await api.cardTags(cardId);
      if (state.selectedGoal !== cardId) return;
      state.goalDetailTags = data.tags || [];
      renderGoalTags();
    } catch (err) {
      if (state.selectedGoal !== cardId) return;
      state.goalDetailTags = [];
      renderGoalTags();
    }
  }

  async function loadGoalDetailLinks(cardId) {
    try {
      const data = await api.cardLinks(cardId);
      if (state.selectedGoal !== cardId) return;
      state.goalDetailLinks = data.links || [];
      renderGoalLinks();
    } catch (err) {
      if (state.selectedGoal !== cardId) return;
      state.goalDetailLinks = [];
      renderGoalLinks();
    }
  }

  async function loadGoalDetailComments(cardId) {
    try {
      const data = await api.cardComments(cardId);
      if (state.selectedGoal !== cardId) return;
      state.goalDetailComments = data.comments || [];
      renderGoalComments();
    } catch (err) {
      if (state.selectedGoal !== cardId) return;
      state.goalDetailComments = [];
      renderGoalComments();
    }
  }

  // -- goal dialog: open/close ------------------------------------------------

  function syncGoalDialog() {
    if (!el.goalDialog) return;
    el.goalDialog.toggleAttribute("hidden", !state.selectedGoal);
    if (!state.selectedGoal) {
      state.seenSeqs.clear();
      state.expandedSeqs.clear();
      state.lastSeq = 0;
      state.editingGoal = false;
      state.goalDetailCard = null;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = "Goal";
      clear(el.goalDetailBody);
      clear(el.goalDetailProgress);
      clear(el.goalDetailTags);
      clear(el.goalDetailLinks);
      clear(el.goalDetailComments);
      el.goalDetailPromptText.textContent = "";
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      el.goalEventsRail.hidden = true;
      clear(el.goalEventsRail);
      el.goalEvents.innerHTML = "";
      el.goalHistory.innerHTML = "";
      setRunning(false);
    }
  }

  // Open a goal's dialog: fetch the card (goal text included), replay
  // its events, and attach the `card-<id>` SSE channel. Backlog cards
  // open in edit mode; every other column is read-only.
  async function openGoal(cardId) {
    try {
      const card = await api.getCard(cardId);
      state.selectedGoal = cardId;
      state.editingGoal = card.column === "backlog";
      state.expandedSeqs.clear();
      // Events-tab state (goal 43): the iteration rail loads in
      // parallel with the event replay; the selection defaults to the
      // latest iteration once the rows arrive.
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      // Goal-tab state (goal 42): the card feeds body/progress/prompt;
      // tags/links/comments load on first activation of the tab.
      state.goalDetailCard = card;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = card.title || "Goal";
      renderGoalEditForm(card);
      renderGoalDetail();
      const data = await api.cardEvents(cardId, 0);
      renderEvents(data.events || []);
      loadGoalIterations(cardId);
      setGoalTab("goal");
      attachStreams();
      syncGoalDialog();
      setMessage("");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function closeGoal() {
    state.selectedGoal = null;
    attachStreams();
    syncGoalDialog();
  }

  // -- goal editing ---------------------------------------------------------

  function renderGoalEditForm(card) {
    const editable = card.column === "backlog";
    el.goalEditForm.toggleAttribute("hidden", !state.editingGoal || !editable);
    el.goalEditTitle.value = card.title || "";
    el.goalEditDescription.value = card.description || "";
    // The goal textarea holds the raw goal text (title line + body),
    // exactly as the server stores it; saving sends it back verbatim.
    const goal = card.goal || {};
    const body = goal.body || "";
    el.goalEditGoal.value = body ? (goal.title || card.title || "") + "\n" + body
      : (goal.title || card.title || "");
  }

  async function saveGoalEdit() {
    if (!state.selectedGoal) return;
    const title = el.goalEditTitle.value.trim();
    if (!title) {
      setMessage("Goal title must not be empty.", "error");
      return;
    }
    try {
      await api.updateCard(state.selectedGoal, {
        title,
        description: el.goalEditDescription.value,
        goal: el.goalEditGoal.value,
      });
      state.editingGoal = false;
      el.goalDialogTitle.textContent = title;
      setMessage("");
      await refresh();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function toggleGoalEdit() {
    if (!state.selectedGoal) return;
    const card = findGoalCard(state.selectedGoal);
    if (!card || card.column !== "backlog") return;
    state.editingGoal = !state.editingGoal;
    renderGoalEditForm(card);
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
        closeGoal();
      }
      // Pipeline events mirrored on the board channel (goal 16): the
      // feature dialog reconciles them in place when it is open.
      if (type === "pipeline_run_started" || type === "pipeline_run_finished"
          || type === "pipeline_step_finished"
          || type === "proposal_materialized") {
        onPipelineEvent(type, data);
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
      appendEvent(event);
      if (isRunningKind(event.kind)) setRunning(true);
      if (TERMINAL_KINDS.has(event.kind)) setRunning(false);
      // Keep the iteration rail current while the loop runs (goal 43):
      // an iteration boundary changes the table's rows.
      if (event.kind === "iteration_start"
          || event.kind === "iteration_end") {
        loadGoalIterations(state.selectedGoal);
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
        onPipelineEvent(eventType, payload);
      });
    }
    // Live transcript rows: the feature channel carries the raw
    // pipeline_events rows (stepId + the goal-event shape).
    stream.subscribe("pipeline_event", (event) => {
      onPipelineEventRow(event);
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
      closeGoal();
    }
    renderBoard();
    syncGoalDialog();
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
      loadGoalIterations(state.selectedGoal);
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
    el.featureTabGoals.addEventListener("click", () => setFeatureTab("goals"));
    el.featureTabPipeline.addEventListener("click", () => setFeatureTab("pipeline"));
    el.featureTabHistory.addEventListener("click", () => setFeatureTab("history"));
    // Goal dialog.
    el.btnGoalClose.addEventListener("click", closeGoal);
    el.btnGoalEdit.addEventListener("click", toggleGoalEdit);
    el.btnSaveGoal.addEventListener("click", saveGoalEdit);
    el.btnGoalStop.addEventListener("click", () => {
      if (state.selectedGoal) stopGoal(state.selectedGoal);
    });
    el.goalTabGoal.addEventListener("click", () => setGoalTab("goal"));
    el.goalTabEvents.addEventListener("click", () => setGoalTab("events"));
    el.goalTabHistory.addEventListener("click", () => setGoalTab("history"));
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
    refresh, renderBoard, openFeature, closeFeature, openGoal, closeGoal,
    moveFeature, moveGoal, startSystem, stopSystem, stopFeature, stopGoal,
    setFeatureTab, setGoalTab, state, wire, refreshSystem,
    // Exposed for tests and the live-update wiring.
    resolveAttention, onPipelineEvent, onPipelineEventRow,
    loadStepTranscript, reloadPipeline,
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
