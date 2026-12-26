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

  // The ask-agent menus live in board-action-menu.js; this shell owns
  // which card the dialog shows and the navigation callback.
  // Navigate to the chat the ask-agent endpoint returned: close the
  // open dialog first (so the user does not land back on the board),
  // The ask-agent menus live in board-action-menu.js; this shell owns
  // which card the dialog shows and the navigation callback.
  // Navigate to the chat the ask-agent endpoint returned: close the
  // open dialog first, switch views through the nav seam main.js
  // provides, then open the chat. Without the seam (an isolated boot)
  // the id is only reported on the message line.
  function openChatForCard(chatId) {
    if (state.selectedFeature) featureDialog.close();
    if (state.selectedGoal) goalDialog.close();
    const chatModule = deps.nav && deps.nav.module("chat");
    if (!deps.nav || !chatModule) {
      setMessage("Agent chat opened: " + chatId);
      return;
    }
    deps.nav.show("chat");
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
      setMessage,
      renderSystem: () => systemModule.renderSystem(),
      refresh: () => refresh(),
    },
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
      archiveFeature: (featureId) => archiveListModule.archive(featureId),
    },
  });

  // The archive view mode: the listing's paging machinery (list) and
  // the view flip (archive), reaching the shell only through the seams
  // below (renderBoard re-renders columns + listing together).
  const archiveListModule = createBoardArchiveListModule({
    el, state, api,
    onRender: () => renderBoard(),
    setMessage,
    schedule: (fn) => requestAnimationFrame(fn),
  });
  const archiveModule = createBoardArchiveModule({
    el, state, list: archiveListModule,
    renderBoard: () => renderBoard(),
    openFeature: (featureId) => featureDialog.open(featureId),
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

  // truncate and formatDate live in format.js; setMessage lives in
  // board-helpers.js (both loaded before this file).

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
    // While the archive view is showing, keep its listing in sync with
    // the server too (the feature_archived SSE path drives this refresh).
    if (state.viewMode === "archive") archiveListModule.loadPage(0, true);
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
