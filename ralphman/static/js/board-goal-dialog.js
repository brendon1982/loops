"use strict";

// The goal dialog shell: the dialog-local state shared with the
// extracted sub-modules, the open/close lifecycle, the tab switcher,
// the edit-form save, and the wiring of the dialog's own buttons.
// Everything the dialog renders and mutates — the three tabs
// (Goal / Events / History), the iteration rail, the event thread
// (replay + live SSE rows, deduped by seq), the tags / links /
// comments blocks, and the inline edit form — lives in the sibling
// modules this shell composes:
//   board-goal-events.js  — the event thread + iteration rail.
//   board-goal-detail.js  — the History tab and the Goal-tab blocks.
//   board-goal-edit.js    — the inline edit form + Edit button.
// Extracted from board.js so the board module keeps only the board
// rendering, the feature dialog and the system controls.
//
// Plain browser script (no modules): loaded before the three sibling
// factories in foot.html / tests/load.js, so this file's factory is
// declared before the siblings' factories are called at module-construction
// time (board.js runs after every script tag).
//
// Closure dependencies are explicit (createGoalDialogModule(deps)):
//   api     — the board API client (same object board.js uses).
//   el      — the goal-dialog entries from board.js's element map.
//   shared  — accessors for the state this module shares with board.js:
//             getSelectedGoal() / setSelectedGoal(id), getSystem(),
//             attachStreams(), refresh(), setRunning(running),
//             resetGoalPhase(). The edit
//             form renders from the full card open() cached in
//             state.goalDetailCard, never from the board list card.
//             Everything else (the event thread,
//             the iteration rail, the Goal-tab blocks, the edit form)
//             is delegated to the sub-modules.
//
// The shared builders (setDialogMessage, buildHistoryRow,
// GOAL_COLUMN_LABELS, wireTabs, anchorEditFormToHeader) live in
// board-helpers.js and the shared log-event renderer
// (buildLogEventNode) in log-renderer.js; the generic helpers
// (createSeqTracker, loadGuarded) live in dom.js, all read as shared
// globals. The scroll helpers (createTabScroll, scrollBottomDeferred)
// live in board-dialog-scroll.js — they defer past the browser's
// async scroll restoration (see that file's header); the duration
// formatter in format.js.

function createGoalDialogModule(deps) {
  const { api, el, shared } = deps;

  // This dialog's own status line: every message the dialog owns is
  // written here (visible, and cleared when the dialog closes).
  const dialogMessage = (text, severity) =>
    setDialogMessage("goal-message", text, severity);

  // The force-progress button's label (the partial seeds it; the
  // visibility toggle below must keep the two in sync so the tooltip
  // never describes a hidden state).
  const FORCE_PROGRESS_LABEL =
    "End this iteration's work now and request a progress report";

  // The force-progress button is only actionable on a wip goal (the
  // server answers 409 otherwise), so it shows — with its label — only
  // while that holds. The partial ships it hidden.
  function renderForceProgressButton() {
    const card = state.goalDetailCard;
    const actionable = Boolean(card && card.column === "wip");
    setHidden(el.btnGoalForceProgress, !actionable);
    if (!actionable) return;
    el.btnGoalForceProgress.title = FORCE_PROGRESS_LABEL;
    el.btnGoalForceProgress.setAttribute("aria-label", FORCE_PROGRESS_LABEL);
  }

  // Dialog-local state: the event thread (replay/dedupe),
  // the Events tab's iteration rail, the Goal tab's blocks, and the
  // edit form. `selectedGoal` stays shared with board.js and is read
  // through the `shared` accessor. `expandedSeqs` (the seq-keyed Set
  // the event thread keys its collapsible bubbles with) is owned by
  // board.js and handed in via deps. The sub-modules receive this
  // object by reference and mutate the same fields.
  const state = {
    // Goal-dialog event state (replay/dedupe, per the old side pane).
    seqTracker: createSeqTracker(),
    expandedSeqs: deps.expandedSeqs,
    // Goal-dialog Events tab: the full event list (kept so
    // selection changes re-render without a refetch), the goal DB's
    // iterations rows grouped by run, and the selection: a run-group
    // key + iteration number, or null for "All".
    goalEvents: [],
    goalIterations: [],
    goalIterationSelection: null,
    editingGoal: false,
    // Generation token for the edit popover's registration in the
    // shared board registry (board.js): each open takes a fresh token
    // and passes it back on close, so a close that re-enters during a
    // re-registration cannot clobber the newer registration.
    editCloseToken: null,
    goalTab: "goal",
    // Goal-tab state: the card the tab was rendered from
    // (body/progress/prompt), the loaded tags/links/comments, and the
    // flag that tags/links/comments have been fetched for the open card.
    goalDetailCard: null,
    goalDetailTags: [],
    goalDetailLinks: [],
    goalDetailComments: [],
    goalDetailLoaded: false,
  };

  // The sub-modules: each factory is a top-level declaration in its
  // sibling file (loaded before board.js), so the factories are all
  // defined when this module is constructed. The detail module's link
  // rows open the linked goal's dialog through the shell's own open(),
  // handed to it as shared.openGoal (the same indirection board.js's
  // feature-dialog bundle uses).
  const events = createGoalEventsModule({ api, el, shared, state });
  const detail = createGoalDetailModule({
    api, el, shared: Object.assign({}, shared, { openGoal: open }), state,
  });
  const edit = createGoalEditModule({ el, shared }, deps, state);

  // -- goal dialog: history --------------------------------------------------

  // The tab switcher: wireTabs toggles the buttons and
  // panels; the side effects (history load / detail extras load) run
  // in onSelect.
  // Per-tab scroll memory (board-dialog-scroll.js): within one open,
  // switching away and back restores each panel's position. The
  // Events tab is deliberately NOT registered — its thread
  // bottom-pins on every entry and never participates in the memory.
  const tabScroll = createTabScroll({
    goal: el.goalDetail,
    history: el.goalHistory,
  });
  // wireTabs switches panels synchronously, so the outgoing tab's
  // position must be recorded from the wrapper around it (before the
  // switch hides the panel); the incoming tab is restored inside
  // onSelect, which wireTabs runs after the unhide.
  const applyGoalTab = wireTabs({
    tabs: {
      goal: { button: el.goalTabGoal, panel: el.goalDetail },
      events: { button: el.goalTabEvents, panel: el.goalEventsWrap },
      history: { button: el.goalTabHistory, panel: el.goalHistory },
    },
    onSelect: (tab) => {
      state.goalTab = tab;
      // Entering the Events tab pins the thread to the bottom — the
      // exempt case, outside the memory. The pin is deferred past
      // the browser's async scroll restoration (the wrap was hidden
      // while another tab showed, so the unhide schedules a restore
      // that would clobber a synchronous pin — see
      // board-dialog-scroll.js). The other tabs go through the
      // memory: a recorded position is restored (clamped to the
      // new extent); the first entry of a panel (memory empty) pins
      // to the top. The memory lives only in this open: open() and
      // the sync() reset path discard it (see board-dialog-scroll.js
      // for the composition with the open-time top-pin).
      if (tab === "events") scrollBottomDeferred(el.goalEvents);
      else tabScroll.onTabEnter(tab);
      if (tab === "history" && shared.getSelectedGoal()) {
        detail.loadHistory(shared.getSelectedGoal());
      }
      if (tab === "goal" && shared.getSelectedGoal()) {
        detail.loadGoalDetailExtras(shared.getSelectedGoal());
      }
    },
  });

  function setGoalTab(tab) {
    const next = tab === "history" ? "history"
      : (tab === "goal" ? "goal" : "events");
    // Record the outgoing tab's position before the switch hides its
    // panel (a hidden panel cannot report its scrollTop). setGoalTab
    // is the only switching entry point, so the wrapper here covers
    // every path — the tab buttons and open()'s setGoalTab("goal").
    if (next !== state.goalTab) tabScroll.onTabLeave(state.goalTab);
    applyGoalTab(next);
  }

  // -- goal dialog: open/close ------------------------------------------------

  function sync() {
    if (!el.goalDialog) return;
    setHidden(el.goalDialog, !shared.getSelectedGoal());
    if (!shared.getSelectedGoal()) {
      state.seqTracker.reset();
      state.expandedSeqs.clear();
      state.editingGoal = false;
      state.goalDetailCard = null;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = "Goal";
      // The Edit button's label belongs to the editing state: reset
      // it with the flag so a reopened dialog never keeps "Cancel".
      el.btnGoalEdit.title = edit.EDIT_LABEL;
      el.btnGoalEdit.setAttribute("aria-label", edit.EDIT_LABEL);
      clear(el.goalDetailTitle);
      clear(el.goalDetailDescription);
      clear(el.goalDetailBody);
      clear(el.goalDetailProgress);
      clear(el.goalDetailTags);
      clear(el.goalDetailLinks);
      clear(el.goalDetailComments);
      // The Edit button is hidden again until a backlog card
      // is opened (the edit module's renderGoalEditButton owns its
      // visibility/label).
      setHidden(el.btnGoalEdit, true);
      // Same for the force-progress button: no goal, no action.
      setHidden(el.btnGoalForceProgress, true);
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      setHidden(el.goalEventsRail, true);
      clear(el.goalEventsRail);
      clear(el.goalEvents);
      clear(el.goalHistory);
      // Discard this open's per-tab scroll memory and defer the
      // top-pins past the browser's post-unhide restoration, so no
      // position survives into a later open (see
      // board-dialog-scroll.js). The panels' content was just
      // cleared: hidden panels collapse to zero scrollHeight (a
      // browser resets their recorded scroll state with it) and
      // cannot take the pin anyway; the first visible entry pins
      // them (the memory-empty top-pin branch in onSelect).
      tabScroll.reset();
      dialogMessage("");
      shared.setRunning(false);
      // The status indicator's two-mode label resets to its default
      // with the dialog (setRunning(false) hides it).
      shared.resetGoalPhase();
    }
  }

  // Open a goal's dialog: fetch the card (goal text included), replay
  // its events, and attach the `card-<id>` SSE channel. Every goal
  // opens read-only: editing is an explicit action via the
  // Edit button, which only backlog cards get (the server refuses
  // edits to other columns with 409).
  async function open(cardId) {
    try {
      const card = await api.getCard(cardId);
      shared.setSelectedGoal(cardId);
      // Always open read-only, whatever the column.
      state.editingGoal = false;
      state.expandedSeqs.clear();
      // Events-tab state: the iteration rail loads in
      // parallel with the event replay; the selection defaults to the
      // latest iteration once the rows arrive.
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      // Goal-tab state: the card feeds body/progress/prompt;
      // tags/links/comments load on first activation of the tab.
      state.goalDetailCard = card;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = card.title || "Goal";
      edit.renderGoalEditForm(card);
      detail.renderGoalDetail();
      renderForceProgressButton();
      // Every open starts from a clean slate: discard any scroll
      // memory left by a previous open (the close-path reset
      // already cleared it, but the reset is idempotent and open()
      // owns the invariant). The reset's top-pins are deferred past
      // the browser's post-unhide scroll restoration (the dialog
      // overlay was hidden while the previous open left the panels
      // scrolled — see board-dialog-scroll.js); they land after
      // sync() below makes the dialog visible.
      tabScroll.reset();
      // Page through the whole event history: the server caps each
      // page, so a single fetch would silently drop every event past
      // the first page. The seq tracker dedupes any overlap with the
      // live SSE channel.
      const eventsList = await api.fetchAllEvents(
        (afterSeq) => api.cardEvents(cardId, afterSeq));
      events.renderEvents(eventsList);
      events.loadGoalIterations(cardId);
      // Reset the remembered tab BEFORE the switch: if the previous
      // open ended on another tab, the save-side wrapper in
      // setGoalTab would otherwise record the OLD tab's stale
      // position (from the old open's panels) into the fresh memory.
      state.goalTab = "goal";
      setGoalTab("goal");
      shared.attachStreams();
      sync();
      dialogMessage("");
    } catch (err) {
      logClientError("goal dialog render", err);
      toast(err.message, "error");
      dialogMessage(err.message, "error");
    }
  }

  function close() {
    // The ask-agent menu belongs to the dialog's lifecycle: whenever
    // the dialog hides (Close button, backdrop click, selection lost),
    // its popover closes too — a reopened dialog must show a closed
    // menu with a fresh question textarea, not a surviving popover.
    if (deps.actionMenu) deps.actionMenu.close();
    // Same for an open edit form: reset the editing state without the
    // re-render dance (the dialog is about to hide anyway) and drop
    // the popover registry's close entry so a stale one can never
    // reach this dialog's closed form.
    state.editingGoal = false;
    if (deps.onEditClosed) {
      deps.onEditClosed(edit.EDIT_POPOVER_KEY, state.editCloseToken);
    }
    shared.setSelectedGoal(null);
    shared.attachStreams();
    sync();
  }

  // -- goal editing ---------------------------------------------------------

  async function saveEdit() {
    if (!shared.getSelectedGoal()) return;
    const title = el.goalEditTitle.value.trim();
    if (!title) {
      toast("Goal title must not be empty.", "error");
      dialogMessage("Goal title must not be empty.", "error");
      el.goalEditTitle.focus();
      return;
    }
    try {
      // The form closes after a successful save and the
      // read-only view refreshes from the updated card. The server
      // returns the updated card (title/description/goal included):
      // cache it and re-render both the form (which hides itself when
      // editingGoal is false) and the read-only blocks, so the dialog
      // never shows stale values.
      const updated = await api.updateCard(shared.getSelectedGoal(), {
        title,
        description: el.goalEditDescription.value,
        goal: el.goalEditGoal.value,
      });
      state.editingGoal = false;
      state.goalDetailCard = updated;
      el.goalDialogTitle.textContent = title;
      edit.renderGoalEditForm(updated);
      detail.renderGoalDetail();
      dialogMessage("");
      await shared.refresh();
    } catch (err) {
      logClientError("goal dialog save edit", err);
      toast(err.message, "error");
      dialogMessage(err.message, "error");
    }
  }

  // The dialog's own buttons (close / edit / save / force-progress).
  // The Stop button stays in board.js: stopping the loop is a
  // board-level action.
  function wire() {
    el.btnGoalClose.addEventListener("click", close);
    el.btnGoalEdit.addEventListener("click", edit.toggleEdit);
    el.btnSaveGoal.addEventListener("click", saveEdit);
    // Force-progress: end the running iteration's work now and request
    // a progress report. The outcome lands on this dialog's own message
    // line and an error toast: a transient confirmation on success, the
    // server's message on a 409/404; the SSE progress_phase events
    // render the rest.
    el.btnGoalForceProgress.addEventListener("click", async () => {
      const cardId = shared.getSelectedGoal();
      if (!cardId) return;
      try {
        await api.forceProgressCard(cardId);
        dialogMessage("Progress report requested.");
      } catch (err) {
        logClientError("goal dialog force progress", err);
        toast(err.message, "error");
        dialogMessage(err.message, "error");
      }
    });
    el.goalTabGoal.addEventListener("click", () => setGoalTab("goal"));
    el.goalTabEvents.addEventListener("click", () => setGoalTab("events"));
    el.goalTabHistory.addEventListener("click", () => setGoalTab("history"));
    // The events tab's per-call actions menu: the events module owns
    // the instance; the dialog only runs its dismissal wiring.
    if (events && events.wire) events.wire();
    // The ask-agent action menu: board.js owns its instance and the
    // navigation callback; the dialog only wires the trigger button.
    if (deps.actionMenu) deps.actionMenu.wire();
  }

  return {
    open, close, sync, wire, setGoalTab,
    appendEvent: events.appendEvent,
    loadGoalIterations: events.loadGoalIterations,
    closeEditPopover: edit.closeEditPopover,
  };
}
