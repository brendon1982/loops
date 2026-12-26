"use strict";

// Board view: a full-width, features-first Kanban. The four columns
// (draft, running, complete, attention) hold FEATURE cards;
// each feature's goals render nested inside its card as a compact list.
// All detail/edit actions happen in dialogs: the feature dialog (edit,
// goal list, history) and the goal dialog (goal body/progress, tags,
// links, comments, the event thread and the column-transition history).
//
// The server is the source of truth: every mutation goes through the
// board API and the UI reconciles from `board`-channel SSE events
// (feature_* / card_* / scheduler_status). The goal dialog replays
// events from the goal DB (GET /api/board/cards/<id>/events) and appends
// live rows from the `card-<id>` channel, deduped by seq — the same
// replay/dedupe pattern chat.js uses. Manual creation is gone from the
// UI: the chat bot is the only creator.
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
    // The board panel: the positioned ancestor (and append target)
    // for the feature-card flyout's anchored popover.
    boardPanel: byId("board-panel"),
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
    btnFeatureArchive: byId("btn-feature-archive"),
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
    btnGoalForceProgress: byId("btn-goal-force-progress"),
    goalDialogCluster: byId("goal-dialog-cluster"),
    btnGoalEdit: byId("btn-goal-edit"),
    btnSaveGoal: byId("btn-goal-save"),
    btnGoalStop: byId("btn-goal-stop"),
    btnGoalClose: byId("btn-goal-close"),
    // The single system-level Start work / Stop work switch.
    btnSystemStart: byId("btn-system-start"),
    btnSystemStop: byId("btn-system-stop"),
    systemStatus: byId("system-status"),
    // Archive view mode (board-archive.js / board-archive-list.js).
    btnBoardArchive: byId("btn-board-archive"),
    boardColumnsGrid: byId("board-columns"),
    boardArchiveView: byId("board-archive-view"),
    boardArchiveList: byId("board-archive-list"),
    boardArchiveSearch: byId("board-archive-search"),
  };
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
    // The visible view mode: "board" or "archive" (the archive toggle
    // flips it; board-archive.js mirrors it into the view).
    viewMode: "board",
    // One loaded page-set of archived features (board-archive-list.js
    // owns the paging bookkeeping).
    archiveFeatures: [],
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

  // Tracks the last refresh-failure toast message; suppresses re-toasting
  // the identical error until a refresh succeeds (avoids toast storms on
  // persistent board-API failures where SSE fires refresh repeatedly).
  let lastRefreshError = null;

  // The ask-agent menus + popover registry live in
  // board-action-wiring.js; the shell supplies the selection accessors
  // and the navigation callback. The wiring module runs at this point
  // (before the dialogs) exactly as the inline construction it replaced
  // did — its deps are function declarations (hoisted) and its state
  // accessors are lazy closures, so the later-initialized bindings are
  // only read when a menu opens.
  const { onEditOpened, onEditClosed, featureActionMenu,
          goalActionMenu, popoverRegistry } = createBoardActionWiringModule({
    el, state, api,
    findFeature: (id) => findFeature(id),
    findGoalCard: (id) => findGoalCard(id),
    openChatForCard: (chatId) => openChatForCard(chatId),
  });
  // Deregistration handle for the card flyout's registry entry (set
  // when the flyout registers in the shared popover registry on open).
  let cardFlyoutClose = null;
  // Navigate to the chat the ask-agent endpoint returned: close the
  // open dialog first, switch views through the nav seam main.js
  // provides, then open the chat. Without the seam (an isolated boot)
  // the id is only reported on an info toast.
  function openChatForCard(chatId) {
    if (state.selectedFeature) featureDialog.close();
    if (state.selectedGoal) goalDialog.close();
    const chatModule = deps.nav && deps.nav.module("chat");
    if (!deps.nav || !chatModule) {
      toast("Agent chat opened: " + chatId, "info");
      return;
    }
    deps.nav.show("chat");
    chatModule.open(chatId);
  }


  // The feature dialog: its own module (board-feature-dialog.js) owns
  // the dialog's rendering and mutation; board.js keeps the selection
  // (`selectedFeature`), the SSE wiring and the Stop action, and
  // delegates through this facade. The edit forms register their close
  // in the shared popover registry when they open (via the
  // onEditOpened/onEditClosed deps below), so an ask-agent menu opening
  // elsewhere can close them — one-open-at-a-time bookkeeping only.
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
      attachStreams: (...args) => streamModule.attachStreams(...args),
      refresh,
      stopFeature: (...args) => systemModule.stopFeature(...args),
      // The archive seam: the shared archive listing module's archive
      // (POST + the optimistic local drop); the dialog closes itself
      // after the POST resolves.
      archiveFeature: (featureId) => archiveListModule.archive(featureId),
      openGoal: (cardId) => goalDialog.open(cardId),
    },
  });

  // The goal dialog: its own module (board-goal-dialog.js and its
  // siblings) owns the dialog's state and rendering; board.js keeps the
  // selection (`selectedGoal`), the SSE wiring and the Stop button, and
  // delegates through this facade.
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
      findGoalCard: (...args) => systemModule.findGoalCard(...args),
      attachStreams: (...args) => streamModule.attachStreams(...args),
      refresh,
      setRunning: (...args) => streamModule.setRunning(...args),
      resetGoalPhase: (...args) => streamModule.resetGoalPhase(...args),
    },
  });

  // -- sub-modules -----------------------------------------------------------
  //
  // The factories are invoked HERE, before the dialogs, so the dialog
  // facades (findGoalCard, attachStreams, setRunning, ...) see
  // initialized bindings; renderSystem and stopFeature are reached
  // through the system module's namespace accessor, never before.
  // The shell's renderBoard entry point: the columns (board-cards.js)
  // AND the archive listing (board-archive.js) render from one call, so
  // every render path — SSE apply, paging append, mode flip — stays one
  // consistent mirror.
  function renderBoard() {
    cardsModule.renderBoard();
    archiveModule.renderArchive();
  }

  const systemModule = createBoardSystemModule({
    el, state, COLUMNS, api,
    shared: {
      renderSystem: () => systemModule.renderSystem(),
      refresh: () => refresh(),
    },
  });

  // The feature-card three-dots flyout (board-card-flyout.js): one
  // instance per board, appended to the board panel (position:
  // relative) and anchored to the trigger that opened it. Its Archive
  // option runs the same archive path the direct button used; the
  // Stop option (running features only) runs the same feature-stop
  // path the former header Stop button used. The Unarchive option
  // (archive-view cards only — board-archive.js builds their triggers
  // with the archived flag) runs the same unarchive path; the board
  // panel is the positioned ancestor for BOTH surfaces, so one shared
  // instance serves the live columns and the archive listing.
  const cardFlyout = createBoardCardFlyoutModule({
    host: el.boardPanel,
    panel: el.boardPanel,
    onBeforeOpen: () => {
      cardFlyoutClose = popoverRegistry.register(
        "card-flyout", () => cardFlyout.close());
      popoverRegistry.closeOthers("card-flyout");
    },
    onAfterClose: () => {
      if (cardFlyoutClose) cardFlyoutClose();
      cardFlyoutClose = null;
    },
    onArchive: (featureId) => archiveListModule.archive(featureId),
    onStop: (featureId) => systemModule.stopFeature(featureId),
    onUnarchive: (featureId) => archiveListModule.unarchive(featureId),
  });

  const cardsModule = createBoardCardsModule({
    el, state, COLUMNS, GOAL_COLUMNS, DESC_MAX, api,
    shared: {
      findFeature,
      renderSystem: () => systemModule.renderSystem(),
      refresh: () => refresh(),
      openFeature: (featureId) => featureDialog.open(featureId),
      openGoal: (cardId) => goalDialog.open(cardId),
      stopFeature: (featureId) => systemModule.stopFeature(featureId),
      cardFlyout,
    },
  });

  // Drop one feature from the live columns, in place (idempotent): the
  // optimistic local half of the archive/unarchive mutations, so the
  // board reconciles before the SSE echo (or without it).
  function dropFromColumns(featureId) {
    for (const column of COLUMNS) {
      const rows = state.columns[column];
      const index = rows.findIndex((f) => f.id === featureId);
      if (index !== -1) rows.splice(index, 1);
    }
  }

  // The archive view mode: the listing's paging machinery (list) and
  // the view flip (archive), reaching the shell only through the seams
  // below (renderBoard re-renders columns + listing together).
  const archiveListModule = createBoardArchiveListModule({
    el, state, api,
    onRender: () => renderBoard(),
    schedule: (fn) => requestAnimationFrame(fn),
    dropFromColumns,
  });
  const archiveModule = createBoardArchiveModule({
    el, state, list: archiveListModule,
    renderBoard: () => renderBoard(),
    openFeature: (featureId) => featureDialog.open(featureId),
    cardFlyout,
  });

  const streamModule = createBoardStreamModule({
    stream, el, state,
    shared: {
      renderSystem: () => systemModule.renderSystem(),
      refresh: () => refresh(),
      archiveList: () => archiveListModule,
    },
    dialogs: {
      closeFeature: () => featureDialog.close(),
      closeGoal: () => goalDialog.close(),
      appendEvent: (event) => goalDialog.appendEvent(event),
      loadGoalIterations: (cardId) => goalDialog.loadGoalIterations(cardId),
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

  // truncate and formatDate live in format.js (loaded before this file).

  // The feature-card rendering and drag-and-drop live in
  // board-cards.js; the Start/Stop work switch and the stop actions in
  // board-system.js; the SSE subscriptions, overlay stream management
  // and the thinking indicator in board-stream.js. This shell keeps
  // the module state, the element map, the dialogs, the refresh and
  // the wiring, and composes the three sub-modules above — their
  // destructured names re-export unchanged (public surface identical).

  async function refresh() {
    try {
      const data = await api.listFeatures();
      const grouped = { draft: [], running: [], complete: [], attention: [] };
      // The server filters archived features out; skip a stray row
      // defensively so it never lands in the draft bucket.
      for (const feature of data.features || []) {
        if (feature.status === "archived") continue;
        const column = grouped[feature.status] ? feature.status : "draft";
        grouped[column].push(feature);
      }
      state.columns = grouped;
      lastRefreshError = null;
    } catch (err) {
      logClientError("board refresh", err);
      if (err.message !== lastRefreshError) {
        lastRefreshError = err.message;
        toast(err.message, "error");
      }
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
    // While the archive view is showing, keep its listing in sync with
    // the server too (the feature_archived SSE path drives this refresh).
    if (state.viewMode === "archive") archiveListModule.loadPage(0, true);
    // Keep the running feature's thinking indicator in sync with the
    // server: a wip goal with a running scheduler is running; anything
    // else is not. The two-mode label is deliberately untouched here:
    // the mode lives on the goal_phase events, and a re-show keeps the
    // last known mode ("thinking" is the default until one arrives).
    if (state.selectedGoal) {
      const card = findGoalCard(state.selectedGoal);
      setRunning(Boolean(card && card.column === "wip"
        && state.system.running));
      // The refresh also keeps the iteration rail current,
      // covering iteration boundaries the SSE channel may have missed.
      goalDialog.loadGoalIterations(state.selectedGoal);
    }
  }

  // The static icon-button table lives in board-helpers.js
  // (createBoardIconButtons); this module passes its button refs once.
  const paintButtonIcons = createBoardIconButtons(el);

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
    // The archive toggle and its search box (the archive module owns
    // the view flip; the listing module owns the debounced search).
    archiveModule.wire();
    // The card flyout's outside-click/Escape dismissal.
    cardFlyout.wireOutside();
  }

  // Re-export the sub-module surfaces unchanged (renderBoard is the
  // shell wrapper defined above); every binding is initialized by the
  // time this runs.
  const {
    moveFeature, onDragOver, onDrop,
  } = cardsModule;
  const {
    renderSystem, findGoalCard, refreshSystem, startSystem,
    stopSystem, stopFeature, stopGoal,
  } = systemModule;
  const {
    wireStream, attachStreams, isRunningKind, setRunning,
  } = streamModule;
  const { toggle: toggleArchive } = archiveModule;

  return {
    refresh, renderBoard, toggleArchive,
    archiveFeature: archiveListModule.archive,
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
