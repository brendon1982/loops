"use strict";

// The feature dialog: everything the dialog renders and
// mutates — the title/description blocks, the inline edit form, the
// goal list (one row per goal with Open/Move actions), the attention
// block with its Resolve action, the history tab, the tab switcher
// (goals / history) and the dialog buttons (close / edit / save /
// stop). Extracted from board.js so the board module keeps only the
// board rendering and the system controls.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createFeatureDialogModule(deps)):
//   api     — the board API client (same object board.js uses).
//   el      — the feature-dialog entries from board.js's element map
//             (featureDialog, featureDialogTitle, featureEditForm,
//             featureEditTitle, featureEditDescription,
//             featureDescription, featureGoals, btnFeature*).
//   shared  — accessors for the state this module shares with board.js:
//             getSelectedFeature(), getSystem(), findFeature(id),
//             attachStreams(), refresh(), stopFeature(id),
//             archiveFeature(id), openGoal(cardId). Everything else
//             (the edit-form flag, the tab state) is private to this
//             module.
//
// Shared builders (setDialogMessage, buildGoalRow, buildHistoryRow,
// wireTabs) in board-helpers.js, scroll helpers (createTabScroll,
// scrollTopTopDeferred) in board-dialog-scroll.js; textNode, clear,
// renderList from dom.js. Messages: #feature-message.

function createFeatureDialogModule(deps) {
  const { api, el, shared } = deps;

  // This dialog's own status line: every message the dialog owns is
  // written here.
  const dialogMessage = (text, severity) =>
    setDialogMessage("feature-message", text, severity);
  // Labels for history rows. History rows for retired statuses (e.g.
  // "attention") may still render — rows are durable data — so the
  // retired label stays alongside the current ones.
  const COLUMN_LABELS = {
    draft: "Draft", running: "Running",
    complete: "Complete", attention: "Attention",
  };

  // The popover registry key this dialog's edit form registers under
  // (board.js owns the registry; the key is shared by both dialogs'
  // edit forms — only one dialog is open at a time).
  const EDIT_POPOVER_KEY = "edit";

  // Per-tab scroll memory (board-dialog-scroll.js): tab switches
  // restore each panel's position within one open; reset at close and
  // open. #feature-description is not a tab panel — no memory.
  const tabScroll = createTabScroll({
    goals: el.featureGoals,
    history: el.featureHistory,
  });

  // Dialog-local state: the edit-form flag and the selected tab
  // (goals / history). `selectedFeature` stays shared with board.js
  // and is read through the `shared` accessor.
  const state = {
    editingFeature: false,
    // Generation token for the edit popover's registration in the
    // shared board registry (board.js): each open takes a fresh token
    // and passes it back on close, so a close that re-enters during a
    // re-registration cannot clobber the newer registration.
    editCloseToken: null,
    featureTab: "goals",
  };

  // -- feature dialog ---------------------------------------------------------

  async function open(featureId) {
    try {
      const feature = await api.getFeature(featureId);
      shared.setSelectedFeature(featureId);
      state.editingFeature = false;
      // The dialog ALWAYS opens on the goals tab: reset the tab
      // state before rendering so no stale remembered tab (from a
      // previous open's switch) can reach render()'s setFeatureTab
      // call — the invariant lives in open(), not its statement
      // order. The scroll-memory reset is likewise idempotent with
      // close()'s, but open() owns it; its top-pins are deferred
      // past the browser's post-unhide restoration (see scroll module).
      state.featureTab = "goals";
      tabScroll.reset();
      render(feature);
      // The goals tab is the opening tab; its top-pin lands through
      // the memory's memory-empty branch. The description is not a
      // tab panel — open-time pin only, deferred the same way.
      setFeatureTab("goals");
      scrollTopTopDeferred(el.featureDescription);
      dialogMessage("");
      // The per-feature channel follows the dialog (the server
      // multiplexes the board base layer onto it, so lifecycle events
      // keep arriving while it is open).
      shared.attachStreams();
    } catch (err) {
      logClientError("feature dialog render", err);
      toast(err.message, "error");
      dialogMessage(err.message, "error");
    }
  }

  function close() {
    if (el.featureDialog) setHidden(el.featureDialog, true);
    shared.setSelectedFeature(null);
    state.editingFeature = false;
    // The dialog always opens on the goals tab: reset the remembered
    // tab so a close can never leave a stale "history" behind. (open()
    // resets it before rendering too; close() covers the paths that
    // hide the dialog without reopening.)
    state.featureTab = "goals";
    // Discard this open's scroll memory; the next open top-pins.
    tabScroll.reset();
    dialogMessage("");
    // The Edit button's label belongs to the editing state: reset it
    // with the flag so a reopened dialog never shows a stale "Cancel".
    renderEditButton();
    // The ask-agent menu belongs to the dialog's lifecycle: whenever
    // the dialog hides (Close button, backdrop click, selection lost),
    // its popover closes too — a reopened dialog must show a closed
    // menu with a fresh question textarea, not a surviving popover.
    if (deps.actionMenu) deps.actionMenu.close();
    // Same for an open edit form: drop the popover registry's close
    // entry so a stale one can never reach this dialog's closed form.
    if (deps.onEditClosed) {
      deps.onEditClosed(EDIT_POPOVER_KEY, state.editCloseToken);
    }
    // Back to the board channel (the feature channel is gone).
    shared.attachStreams();
  }

  function render(feature) {
    if (!el.featureDialog) return;
    setHidden(el.featureDialog, false);
    el.featureDialogTitle.textContent = feature.title || "Feature";
    // The Stop button shows while the feature's loop is in flight.
    const system = shared.getSystem();
    const inFlight = feature.status === "running"
      && system.running
      && system.currentFeatureId === feature.id;
    setHidden(el.btnFeatureStop, !inFlight);
    // An archived feature is out of the way: the archive view's card
    // flyout owns its actions (Unarchive), so this dialog hides its
    // mutating affordances for it. Archive additionally hides while
    // the feature's loop is in flight (the server 409s an archive then).
    const archived = feature.status === "archived";
    setHidden(el.btnFeatureAskAgent, archived);
    setHidden(el.btnFeatureEdit, archived);
    setHidden(el.btnFeatureArchive,
      inFlight || archived);
    // An archived feature never shows the edit form: if this render
    // lands while the form is open, close it (flag cleared before the
    // form render, popover registry entry dropped through the existing
    // close path).
    if (archived && state.editingFeature) {
      state.editingFeature = false;
      if (deps.onEditClosed) {
        deps.onEditClosed(EDIT_POPOVER_KEY, state.editCloseToken);
      }
    }
    renderEditButton();
    renderDescription(feature);
    renderEditForm(feature);
    renderGoals(feature);
    renderAttention(feature);
    loadFeatureHistory(feature.id);
    setFeatureTab(state.featureTab);
  }

  // -- attention block -----------------------------------------------------

  // The needs-attention block: why the feature needs attention (the
  // coordinator's explanatory note in the description, or a failed-goals
  // summary) plus the resolve affordance (move the feature back to
  // running). Rendered above the goals list only while the
  // needs_attention flag is set (flag-driven; status no longer carries it).
  function buildAttentionBlock(feature) {
    const failed = (feature.cards || [])
      .filter((card) => card.column === "failed");
    let why = "";
    const note = attentionNote(feature);
    if (note) {
      why = note;
    } else if (failed.length > 0) {
      why = failed.length + (failed.length === 1
        ? " goal failed" : " goals failed") + ": "
        + failed.map((card) => displayName(card)).join(", ")
        + ". Resolve the failed goal(s) to clear the flag.";
    }
    // The why line: sprite icon plus trusted, non-user text (the note
    // is the coordinator's own prose — safe under the innerHTML rule).
    // The icon renders via the html: prop (icon() returns a trusted
    // markup string; a direct h() child would become visible text).
    // The icon stays its own element child and the why text its own
    // text child — never one merged innerHTML string — so both pieces
    // stay addressable.
    return h("div", { class: "board-attention" },
      why && h("div", { class: "board-attention-why" },
        h("span", { html: icon("exclamation-triangle", { size: "sm" }) }),
        why),
      feature.needs_attention && h("button", {
        type: "button",
        class: "board-attention-resolve",
        text: "Resolve",
        on: { click: () => resolveAttention(feature.id) },
      }));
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
      dialogMessage("");
      await shared.refresh();
      if (shared.getSelectedFeature() === featureId) {
        const feature = await api.getFeature(featureId);
        render(feature);
      }
    } catch (err) {
      logClientError("feature dialog attention resolve", err);
      toast(err.message, "error");
      dialogMessage(err.message, "error");
    }
  }

  // The attention block sits at the top of the goals section. When
  // the section is empty renderEmpty owns the container's children,
  // so the block goes in alone; otherwise the keyed goal render goes
  // first and the block is inserted above it.
  function renderAttention(feature) {
    if (!feature.needs_attention) return;
    if ((feature.cards || []).length === 0) {
      renderEmpty(el.featureGoals, "board-history-empty",
        "No goals yet. Ask the chat bot to create some.");
    }
    const block = buildAttentionBlock(feature);
    if ((feature.cards || []).length === 0) {
      el.featureGoals.appendChild(block);
      return;
    }
    el.featureGoals.insertBefore(block, el.featureGoals.firstChild);
  }

  // -- history tab ----------------------------------------------------------

  async function loadFeatureHistory(featureId) {
    try {
      const data = await api.featureHistory(featureId);
      renderFeatureHistory(data.history || []);
    } catch (err) {
      logClientError("feature history load", err);
      renderEmpty(el.featureHistory, "board-history-empty", err.message);
    }
  }

  // Keyed by history row id: rows survive re-renders like every other
  // board list. The row builder is the feature-local one
  // (board-feature-history.js): the shared buildHistoryRow for the
  // plain status rows plus the ``worktree_created`` rows with their
  // branch/path detail.
  function renderFeatureHistory(rows) {
    if (!rows || rows.length === 0) {
      renderEmpty(el.featureHistory, "board-history-empty", "No history yet.");
      return;
    }
    renderList(el.featureHistory, rows, (row) => row.id,
      (row) => buildFeatureHistoryRow(row, COLUMN_LABELS));
  }

  // -- tab switcher ---------------------------------------------------------

  // The tab switcher: wireTabs toggles the buttons and panels; the
  // side effect (recording the tab in the dialog state) runs in
  // onSelect; the per-tab scroll memory (created above) restores the
  // entering panel's position.
  const applyFeatureTab = wireTabs({
    tabs: {
      goals: { button: el.featureTabGoals, panel: el.featureGoals },
      history: { button: el.featureTabHistory, panel: el.featureHistory },
    },
    onSelect: (tab) => {
      state.featureTab = tab;
      // Restore the entering tab's position (clamped to the panel's
      // current extent); a first entry pins to the top. Runs after
      // wireTabs unhid the panel — a scrollTop write to a display:
      // none container is a silent no-op.
      tabScroll.onTabEnter(tab);
    },
  });

  function setFeatureTab(tab) {
    const next = tab === "history" ? "history" : "goals";
    // Record the outgoing tab before the switch hides it: a hidden
    // panel cannot report its scrollTop.
    if (next !== state.featureTab) tabScroll.onTabLeave(state.featureTab);
    applyFeatureTab(next);
  }

  // The full description under the title (the board card truncates it;
  // the dialog shows everything). Hidden when empty.
  function renderDescription(feature) {
    clear(el.featureDescription);
    const text = (feature.description || "").trim();
    if (!text) {
      setHidden(el.featureDescription, true);
      return;
    }
    el.featureDescription.appendChild(
      textNode("board-feature-description-text", text));
    setHidden(el.featureDescription, false);
  }

  // The Edit button is icon-only (pencil, painted by board.js), so its
  // Edit/Cancel state is carried by the tooltip and accessible name:
  // the label flips while the form is open, mirroring the goal
  // dialog's toggle, so the toggle is self-explanatory from the
  // header cluster.
  function renderEditButton() {
    const editing = state.editingFeature;
    const label = editing ? "Cancel editing this feature" : "Edit this feature";
    el.btnFeatureEdit.title = label;
    el.btnFeatureEdit.setAttribute("aria-label", label);
  }

  function renderEditForm(feature) {
    setHidden(el.featureEditForm, !state.editingFeature);
    // One popover at a time: when the form is open, close any other
    // board popover (an ask-agent menu in any dialog) via the shared
    // registry's close-others callback (board.js wires it).
    if (state.editingFeature && deps.onEditOpened) {
      const token = {};
      state.editCloseToken = token;
      deps.onEditOpened(EDIT_POPOVER_KEY, () => closeEditPopover(token));
    }
    // The form is a floating popover: anchor it directly against the
    // Edit button while it is open (the helper falls back to the CSS
    // anchor when no layout engine is available).
    if (state.editingFeature) {
      anchorEditFormToHeader(el.featureDialog, el.btnFeatureEdit,
        el.featureEditForm);
    }
    renderEditButton();
    el.featureEditTitle.value = feature.title || "";
    el.featureEditDescription.value = feature.description || "";
  }

  function toggleEdit() {
    if (!shared.getSelectedFeature()) return;
    state.editingFeature = !state.editingFeature;
    const feature = shared.findFeature(shared.getSelectedFeature());
    if (feature) renderEditForm(feature);
  }

  async function saveEdit() {
    if (!shared.getSelectedFeature()) return;
    const title = el.featureEditTitle.value.trim();
    if (!title) {
      toast("Feature title must not be empty.", "error");
      dialogMessage("Feature title must not be empty.", "error");
      el.featureEditTitle.focus();
      return;
    }
    try {
      await api.updateFeature(shared.getSelectedFeature(), {
        title,
        description: el.featureEditDescription.value,
      });
      state.editingFeature = false;
      el.featureDialogTitle.textContent = title;
      dialogMessage("");
      await shared.refresh();
    } catch (err) {
      logClientError("feature dialog save edit", err);
      toast(err.message, "error");
      dialogMessage(err.message, "error");
    }
  }

  // The goal list inside the feature dialog: one row per goal with
  // per-goal actions (open the goal dialog, move). Keyed by goal id so
  // rows survive re-renders (the dialog re-renders on every refresh).
  function renderGoals(feature) {
    const cards = feature.cards || [];
    if (cards.length === 0) {
      renderEmpty(el.featureGoals, "board-history-empty",
        "No goals yet. Ask the chat bot to create some.");
      return;
    }
    renderList(el.featureGoals, cards, (goal) => goal.id,
      (goal) => buildDialogGoalRow(goal));
  }

  // One dialog goal row: the shared buildGoalRow (board-helpers.js).
  // Clicking the row itself opens the goal dialog (the pointer cursor
  // comes from .board-goal-row in board.css); the Move button and its
  // visibility rule stay (Move exists only for backlog-equivalent
  // states; the server is authoritative for the rest) and keeps its
  // stopPropagation so it never also opens the dialog.
  function buildDialogGoalRow(goal) {
    return buildGoalRow(goal, {
      onRowClick: (goalId) => shared.openGoal(goalId),
      onMove: (goalId) => moveGoal(goalId, "todo"),
      canMove: (column) => column === "backlog" || column === "todo",
    });
  }

  // Move a goal (card) to a column via the card move endpoint.
  async function moveGoal(cardId, column) {
    try {
      await api.moveCard(cardId, column);
      dialogMessage("");
      await shared.refresh();
      if (shared.getSelectedFeature()) {
        const feature = await api.getFeature(shared.getSelectedFeature());
        renderGoals(feature);
      }
    } catch (err) {
      logClientError("feature dialog move goal", err);
      toast(err.message, "error");
      dialogMessage(err.message, "error");
    }
  }

  // The dialog's own buttons (close / edit / save / stop) plus its tab
  // switcher (goals / history).
  function wire() {
    el.btnFeatureClose.addEventListener("click", close);
    el.btnFeatureEdit.addEventListener("click", toggleEdit);
    el.btnSaveFeature.addEventListener("click", saveEdit);
    el.btnFeatureStop.addEventListener("click", () => {
      if (shared.getSelectedFeature()) {
        shared.stopFeature(shared.getSelectedFeature());
      }
    });
    el.btnFeatureArchive.addEventListener("click", async () => {
      const featureId = shared.getSelectedFeature();
      if (!featureId) return;
      // Archive through the shared seam (POST + optimistic local drop),
      // then close: the feature_archived SSE echo would close the
      // dialog too, but the local close keeps the dialog from lingering
      // on a feature that is no longer a board card.
      await shared.archiveFeature(featureId);
      close();
    });
    el.featureTabGoals.addEventListener("click", () => setFeatureTab("goals"));
    el.featureTabHistory.addEventListener("click", () => setFeatureTab("history"));
    // The ask-agent action menu: board.js owns its instance and the
    // navigation callback; the dialog only wires the trigger button.
    if (deps.actionMenu) deps.actionMenu.wire();
  }

  // Close the edit popover from the outside: the shared popover
  // registry's close entry (board.js) calls this when another board
  // popover opens, so only one popover is open at a time. It is a no-op
  // while the form is closed.
  function closeEditPopover(token) {
    if (!state.editingFeature) return;
    // Stale-generation guard: the registry's re-registration closes
    // the PREVIOUS close entry while the NEW registration (with a
    // fresh token) is already in flight. A close carrying a token
    // older than the current one must not touch the editing state —
    // the fresh registration owns it from here on.
    if (token && token !== state.editCloseToken) return;
    state.editingFeature = false;
    // Drop the popover registry's close entry: this form just closed
    // through its own close entry (or an ask-agent open), so the
    // registry must not carry a stale one. The token guards the
    // generation: when this close runs re-entrantly inside a
    // re-registration (board.js's registry closes the previous entry
    // while installing the new one), the newer registration's token
    // already replaced this one's, so the stale call is ignored and
    // the fresh handle survives.
    if (deps.onEditClosed) {
      deps.onEditClosed(EDIT_POPOVER_KEY, token || state.editCloseToken);
    }
    renderEditForm(shared.findFeature(shared.getSelectedFeature()));
    renderEditButton();
  }

  return {
    open, close, render, renderGoals, moveGoal, wire,
    setFeatureTab, resolveAttention, closeEditPopover,
  };
}
