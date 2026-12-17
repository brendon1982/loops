"use strict";

// Board view: a full-width, features-first Kanban. The four columns
// (draft, running, complete, attention) hold FEATURE cards;
// each feature's goals render nested inside its card as a compact list.
// All detail/edit actions happen in dialogs: the feature dialog (edit,
// goal list, history) and the goal dialog (the old side-pane card
// detail: events, history, editing).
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
    featureHistory: byId("feature-history"),
    featureTabGoals: byId("feature-tab-goals"),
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
  // The history-row labels for these statuses live in
  // board-feature-dialog.js (COLUMN_LABELS); the goal labels live in
  // board-helpers.js.
  const COLUMNS = ["draft", "running", "complete", "attention"];
  // Goal columns, in board order (mirrors board.COLUMNS). The column
  // labels and the history-row reason labels live in board-helpers.js
  // (shared with the dialog modules).
  const GOAL_COLUMNS = ["backlog", "todo", "wip", "done", "failed"];
  const DESC_MAX = 160;

  const state = {
    // status -> [feature] (server order within each status).
    columns: { draft: [], running: [], complete: [], attention: [] },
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
      halted: null,
    },
    dragging: null,        // { id, from } while a drag is in flight
    // The dialog overlay stream's channel name ("card-<id>" or
    // "feature-<id>") currently attached, or null. Tracked here so the
    // next attachStreams() can close a stale overlay per-key without
    // disturbing the permanent board channel stream. Not part of the
    // rendered board state.
    overlayChannel: null,
    // Seq-keyed expansion state for collapsible event bubbles. Shared
    // by the goal dialog's event thread (board-goal-dialog.js), exactly
    // as in the pre-split code.
    expandedSeqs: new Set(),
  };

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

  // One popover at a time across the board: the popovers (each
  // dialog's ask-agent menu and inline edit form) register here, and
  // opening one closes any other open popover first (board-helpers.js
  // owns the registry factory). The menu instances pass their key at
  // open time via onBeforeOpen; the dialogs register their edit form
  // (under the shared "edit" key — only one dialog is open at a time,
  // so re-registering replaces the other dialog's close entry) when
  // their edit form opens via onEditOpened.
  const popoverRegistry = createBoardPopoverRegistry();
  // Deregistration handles for the menu instances: each menu registers
  // itself in the registry on open (onBeforeOpen) and hands its close
  // entry back here; onAfterClose (fired by close()) calls it so the
  // registry never carries a closed menu. Identity-guarded by the
  // registry, so a stale handle is a no-op.
  const menuClose = {};
  // Deregistration handle + generation token for the dialogs' edit
  // form: the dialog hands the form's close closure in via onEditOpened
  // (keyed — both dialogs share the edit key). Each open takes a fresh
  // token; onEditClosed only clears the handle when it still belongs
  // to the caller's generation. Without the token, a close re-entering
  // during a re-registration (the previous close closure runs inside
  // register() and re-renders the dialog) would clear — or worse,
  // re-run — the NEW handle the re-registering call is about to store.
  // The registry's own identity guard makes a stale handle a no-op,
  // but the token is what keeps the generation bookkeeping correct.
  let editClose = null;
  let editToken = null;
  const onEditOpened = (key, closeFn) => {
    editToken = {};
    editClose = popoverRegistry.register(key, closeFn);
    // One popover at a time: registering replaces any prior edit-form
    // entry, and closing any other open popover (an ask-agent menu in
    // any dialog) enforces the exclusivity when edit opens.
    popoverRegistry.closeOthers(key);
  };
  const onEditClosed = (key, token) => {
    if (token && token !== editToken) return;
    if (editClose) editClose();
    editClose = null;
  };

  const featureActionMenu = createBoardActionMenuModule({
    api,
    el: {
      btnAskAgent: el.btnFeatureAskAgent,
      btnCluster: el.featureDialogCluster,
      dialog: el.featureDialog,
    },
    onBeforeOpen: () => {
      menuClose["feature-ask"] = popoverRegistry.register(
        "feature-ask", () => featureActionMenu.close());
      popoverRegistry.closeOthers("feature-ask");
    },
    onAfterClose: () => {
      if (menuClose["feature-ask"]) menuClose["feature-ask"]();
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
    onBeforeOpen: () => {
      menuClose["goal-ask"] = popoverRegistry.register(
        "goal-ask", () => goalActionMenu.close());
      popoverRegistry.closeOthers("goal-ask");
    },
    onAfterClose: () => {
      if (menuClose["goal-ask"]) menuClose["goal-ask"]();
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
  // history tab, attention block, dialog buttons); board.js keeps the
  // selection (`selectedFeature`), the SSE wiring and the Stop
  // action, and delegates through this facade. The shared builders it
  // needs (setMessage) live in board-helpers.js. The ask-agent menu
  // instance (board-action-menu.js) is handed in for its wire() only.
  // The edit forms register their close in the shared registry when
  // they open (via the onEditOpened/onEditClosed deps below), so an
  // ask-agent menu opening elsewhere can close them — one-open-at-a-time
  // bookkeeping only; the edit form's own content and save path are
  // untouched.

  const featureDialog = createFeatureDialogModule({
    api,
    el,
    actionMenu: featureActionMenu,
    onEditOpened,
    onEditClosed,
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
  });

  // The goal dialog: its own module owns the dialog's state
  // and rendering; board.js keeps the selection (`selectedGoal`), the
  // SSE wiring and the Stop button, and delegates through this facade.
  // The shared builders it needs (setMessage, buildHistoryRow) live in
  // board-helpers.js and are read as shared globals. The ask-agent menu instance (board-action-menu.js) is
  // handed in for its wire() only.
  const goalDialog = createGoalDialogModule({
    api,
    el,
    actionMenu: goalActionMenu,
    expandedSeqs: state.expandedSeqs,
    onEditOpened,
    onEditClosed,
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
  // The board's columns are reconciled as ONE keyed list, not one
  // renderList call per column: a feature that moves between columns must
  // keep its node, and per-column renderList calls would each only see their own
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
  // indicator, goal count + per-column summary, the nested goal list,
  // and the Stop button while a loop is in flight.
  // Built once per feature id; later renders call `update` to mutate
  // the node in place (the dragstart handler reads the current feature
  // and column from the node's dataset, so a moved card keeps working).
  function buildFeatureCard(feature, column) {
    const title = h("div", { class: "board-card-title" });
    // The icon renders via the html: prop (icon() returns a trusted
    // markup string; a direct h() child would become visible text).
    // `update` only toggles `hidden`, so the children survive
    // re-renders, and the label stays a real text node the test
    // harness can address.
    const attention = h("div", {
      class: "board-feature-attention",
      hidden: true,
    }, h("span", { html: icon("exclamation-triangle", { size: "sm" }) }),
      " needs attention");
    const desc = h("div", { class: "board-card-desc" });
    const summary = h("div", { class: "board-feature-summary" });
    // The nested goal list: a compact row per goal (title, column
    // state, failed indicator). Clicking a goal opens the goal dialog.
    // Keyed by goal id, like the columns themselves.
    const goals = h("div", { class: "board-feature-goals" });
    // The card's header row: the title left, the Stop action right.
    const header = h("div", { class: "board-card-header" });
    // The Stop button appears only while this feature's loop runs.
    // Icon-only: the title/aria-label carry the action description
    // (the svg is aria-hidden, per the trusted-markup rule in icons.js).
    const stop = h("button", {
      type: "button",
      class: "danger board-card-stop icon-only",
      title: "Stop this feature's running loop",
      "aria-label": "Stop this feature's running loop",
      on: { click: (event) => {
        event.stopPropagation();
        stopFeature(div.dataset.featureId);
      } },
    }, h("span", { html: icon("stop", { size: "sm" }) }));
    header.appendChild(title);
    header.appendChild(stop);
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
    }, header, attention, desc, summary, goals);

    function update(next, nextColumn) {
      div.dataset.column = nextColumn;
      div.className = "board-card board-feature board-feature-" + nextColumn;
      title.textContent = displayName(next);
      setHidden(attention, !next.needs_attention);
      desc.textContent = next.description
        ? truncate(next.description, DESC_MAX) : "";
      setHidden(desc, !next.description);
      summary.textContent = goalSummary(next);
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

  // The cap on the feature title in the halted system-status line; the
  // shared truncate helper keeps it on one line.
  const TITLE_MAX = 60;

  // The single Start work / Stop work switch. What it starts/stops under
  // the hood (scheduler + coordinator) is transparent to the UI: the
  // button drives the system-level endpoints only.
  function renderSystem() {
    const running = Boolean(state.system.running);
    if (el.btnSystemStart) el.btnSystemStart.disabled = running;
    // Show/hide contract: the Stop button only exists in the cluster
    // while the system runs (the partial ships it hidden). Disabled
    // alone is not enough — a greyed square still paints.
    if (el.btnSystemStop) {
      el.btnSystemStop.disabled = !running;
      setHidden(el.btnSystemStop, !running);
    }
    if (el.systemStatus) {
      // Line precedence: Stopped > Halted > Working. A halt (any
      // feature needs attention) blocks NEW picks queue-wide; even if
      // a loop is technically in flight, the halt is the actionable
      // state, so it outranks "Working". The buttons still reflect
      // the raw running flag.
      const halted = state.system.halted;
      let text;
      if (!running) {
        text = "Stopped";
      } else if (halted) {
        text = 'Halted: "' + truncate(halted.featureTitle, TITLE_MAX)
          + '" needs attention';
      } else {
        const current = state.system.currentCardId;
        const card = current ? findGoalCard(current) : null;
        text = "Working" + (card ? ": " + card.title : "");
      }
      el.systemStatus.textContent = text;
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
  // controls. Called once on boot and on navigation to the board view
  // (registry meta); steady-state freshness comes from the board
  // stream's scheduler_status events.
  async function refreshSystem() {
    try {
      const data = await api.schedulerStatus();
      state.system = {
        running: Boolean(data.running),
        currentCardId: data.currentCardId || null,
        currentFeatureId: (data.coordinator && data.coordinator.currentFeatureId) || null,
        coordinatorRunning: Boolean(data.coordinator && data.coordinator.running),
        // Only a running payload carries ``halted``; a minimal
        // start/stop event omits it, so the last known halt is kept
        // rather than cleared by a payload that never reported it.
        halted: "halted" in data ? (data.halted || null)
                                 : state.system.halted,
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
  // (`selectedFeature`), the SSE wiring and the Stop action. The
  // shared history-row builder lives in board-helpers.js (both
  // dialogs use it).

  // -- SSE wiring ----------------------------------------------------------------

  function wireStream() {
    if (!stream) return;
    // Board channel: feature/card lifecycle and system status. The server
    // is authoritative — every event triggers a refresh so the board
    // always reflects the database, not the local mutation.
    // Wire shape per channel: on card-/feature- streams the server
    // multiplexes the board base layer into the same connection, each
    // board event wrapped as {channel: "board", type, data} under the
    // "board" event name; on the plain "board" channel the server
    // delivers each event under its own name (event: card_moved) and
    // the events registry re-dispatches it under "board" in the same
    // {channel, type, data} shape. One handler, one shape on every
    // channel (the live-update win: a card_moved refreshes the board
    // even while the goal dialog is open).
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
      if (type === "scheduler_status" && data) {
        state.system = {
          running: Boolean(data.running),
          currentCardId: data.currentCardId || null,
          currentFeatureId: (data.coordinator && data.coordinator.currentFeatureId) || null,
          coordinatorRunning: Boolean(data.coordinator && data.coordinator.running),
          // Keep the last known halt when the event omits the field
          // (the minimal start/stop publishes do not report it).
          halted: "halted" in data ? (data.halted || null)
                                   : state.system.halted,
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
  }

  // Stream layout: the board channel stream is attached once and stays
  // live permanently (including while the chat view is visible) — board
  // events keep triggering refresh() whatever the current view is. A
  // dialog overlay is a SEPARATE stream scoped to the open dialog
  // ("card-<id>" for the goal dialog, "feature-<id>" for the feature
  // dialog), attached on open and dropped per-key on close; the server
  // multiplexes the board base layer onto overlay connections too, but
  // that is irrelevant here — the board's own stream never goes away.
  // Closing the overlay touches only its own key: the board stream
  // (and the chat view's streams) stay live. attach/attachChannel are
  // per-key no-ops when the stream is already live, so calling this on
  // every open/close is idempotent.
  function attachStreams() {
    if (!stream) return;
    stream.attachChannel("board");
    let overlay = null;
    if (state.selectedGoal) overlay = "card-" + state.selectedGoal;
    else if (state.selectedFeature) {
      overlay = "feature-" + state.selectedFeature;
    }
    // Drop the previous overlay when it is no longer the one wanted
    // (dialog closed, or the selection moved to another dialog).
    if (state.overlayChannel && state.overlayChannel !== overlay) {
      stream.closeKey("channel:" + state.overlayChannel);
    }
    state.overlayChannel = overlay;
    if (overlay) stream.attachChannel(overlay);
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
      const grouped = { draft: [], running: [], complete: [], attention: [] };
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

  // Static button markup for the icon-adorned controls: a table of
  // [button, markup, prepend] built once at module construction from
  // icon() constants (no user data — the trusted-markup innerHTML
  // rule in dom.js). Icon-only buttons keep their aria-label + title
  // in the partial. The .icon guard keeps a re-wire from duplicating
  // an icon; the innerHTML string concat is safe because the parsed
  // label is plain text and every markup string is a trusted constant.
  const ICON_BUTTONS = [
    // System: play before the Start label, stop before the Stop label.
    [el.btnSystemStart, icon("play"), true],
    [el.btnSystemStop, icon("stop"), true],
    // Ask agent: question-mark-circle before the (empty) icon-only label.
    [el.btnFeatureAskAgent, icon("question-mark-circle"), true],
    [el.btnGoalAskAgent, icon("question-mark-circle"), true],
    // Stop: plain square stop before the label (dialog + system variants).
    [el.btnFeatureStop, icon("stop"), true],
    [el.btnGoalStop, icon("stop"), true],
    // Close: icon-only compact buttons (the partial owns the
    // aria-label, title and empty content).
    [el.btnFeatureClose, icon("x-mark"), true],
    [el.btnGoalClose, icon("x-mark"), true],
  ];

  function paintButtonIcons() {
    for (const [button, markup, prepend] of ICON_BUTTONS) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = prepend ? markup + button.innerHTML
        : button.innerHTML + markup;
    }
    // The Edit buttons are icon-only toggles like the rest of the
    // cluster: paint the pencil once. The dialogs own the button's
    // title/aria-label (they flip it while the edit form is open).
    for (const button of [el.btnFeatureEdit, el.btnGoalEdit]) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = icon("pencil-square");
    }
  }

  function wire() {
    paintButtonIcons();
    for (const column of COLUMNS) {
      const list = el.boardColumns[column];
      if (!list) continue;
      list.addEventListener("dragover", (event) => onDragOver(event, column));
      list.addEventListener("drop", (event) => onDrop(event, column));
    }
    el.btnSystemStart.addEventListener("click", startSystem);
    el.btnSystemStop.addEventListener("click", stopSystem);
    // Feature dialog: the dialog module wires its own buttons (close /
    // edit / save / stop) and its own tab switcher.
    featureDialog.wire();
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
    setFeatureTab: featureDialog.setFeatureTab,
    setGoalTab: goalDialog.setGoalTab,
    state, wire, refreshSystem,
    // Exposed for tests: the attention resolve action lives in the
    // feature dialog module (board-feature-dialog.js).
    resolveAttention: featureDialog.resolveAttention,
  };
}

// Registration (registry.js): the board view refreshes at boot and when
// navigated to (board + system status). No repeating poll: the board
// stream subscription already applies pushed scheduler_status events,
// so the one-shot status fetch here is only the initial-load path for
// the window before the first event arrives. (A dropped scheduler_status
// event leaves the indicator stale until the next board event -- a
// deliberate tradeoff for the single-user single-surface app.)
registerView("board", createBoardModule, {
  viewId: "board-view",
  refresh: (mod) => { mod.refresh(); mod.refreshSystem(); },
  onShow: (mod) => { mod.refresh(); mod.refreshSystem(); },
});
