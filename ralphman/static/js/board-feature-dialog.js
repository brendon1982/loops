"use strict";

// The feature dialog: everything the dialog renders and
// mutates — the title/description blocks, the inline edit form, the
// goal list (one row per goal with Open/Move actions) and the dialog
// buttons (close / edit / save / stop). Extracted from board.js so the
// board module keeps only the board rendering, the pipeline section
// wiring and the system controls.
//
// The pipeline section, the history tab and the tab switcher live in
// board-pipeline.js; this module delegates to it through the
// `pipeline` facade board.js hands in, so the pipeline rendering is
// never duplicated.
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
//             openGoal(cardId). Everything else (the edit-form flag)
//             is private to this module.
//   pipeline — the pipeline module facade (board-pipeline.js): reset(),
//             load(), setFeatureTab(), renderFeaturePipeline(),
//             loadFeatureHistory().
//
// The shared builders (setMessage, buildGoalRow) live in
// board-helpers.js and are read as shared globals, like textNode,
// clear and renderList from dom.js.

function createFeatureDialogModule(deps) {
  const { api, el, shared, pipeline } = deps;

  // Dialog-local state: the edit-form flag. `selectedFeature`
  // stays shared with board.js and is read through the `shared`
  // accessor.
  const state = {
    editingFeature: false,
  };

  // -- feature dialog ---------------------------------------------------------

  async function open(featureId) {
    try {
      const feature = await api.getFeature(featureId);
      shared.setSelectedFeature(featureId);
      state.editingFeature = false;
      // Reset the pipeline section state for the newly opened feature.
      pipeline.reset();
      render(feature);
      pipeline.setFeatureTab("goals");
      setMessage("");
      // The per-feature pipeline channel follows the feature dialog.
      shared.attachStreams();
      // Load the rich pipeline payload (runs + steps + proposals).
      await pipeline.load(featureId, feature);
    } catch (err) {
      logClientError("feature dialog render", err);
      setMessage(err.message, "error");
    }
  }

  function close() {
    shared.setSelectedFeature(null);
    state.editingFeature = false;
    // The Edit button's label belongs to the editing state: reset it
    // with the flag so a reopened dialog never shows a stale "Cancel".
    renderEditButton();
    pipeline.reset();
    // The ask-agent menu belongs to the dialog's lifecycle: whenever
    // the dialog hides (Close button, backdrop click, selection lost),
    // its popover closes too — a reopened dialog must show a closed
    // menu with a fresh question textarea, not a surviving popover.
    if (deps.actionMenu) deps.actionMenu.close();
    if (el.featureDialog) setHidden(el.featureDialog, true);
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
    renderEditButton();
    renderDescription(feature);
    renderEditForm(feature);
    renderGoals(feature);
    pipeline.renderFeaturePipeline(feature);
    pipeline.loadFeatureHistory(feature.id);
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

  // The Edit button flips its label while the form is open ("Cancel"),
  // mirroring the goal dialog's Edit/Cancel toggle, so the toggle is
  // self-explanatory from the footer cluster.
  function renderEditButton() {
    el.btnFeatureEdit.textContent = state.editingFeature ? "Cancel" : "Edit";
  }

  function renderEditForm(feature) {
    setHidden(el.featureEditForm, !state.editingFeature);
    // The form is a floating popover: seat it above the footer cluster
    // while it is open (the helper falls back to the CSS anchor when
    // no layout engine is available).
    if (state.editingFeature) {
      anchorEditFormToFooter(el.featureDialog, el.btnFeatureEdit,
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
      setMessage("Feature title must not be empty.", "error");
      return;
    }
    try {
      await api.updateFeature(shared.getSelectedFeature(), {
        title,
        description: el.featureEditDescription.value,
      });
      state.editingFeature = false;
      el.featureDialogTitle.textContent = title;
      setMessage("");
      await shared.refresh();
    } catch (err) {
      logClientError("feature dialog save edit", err);
      setMessage(err.message, "error");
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

  // One dialog goal row: the shared buildGoalRow (board-helpers.js)
  // with the Open/Move buttons and the Move visibility rule (Move
  // exists only for backlog-equivalent states; the server is
  // authoritative for the rest).
  function buildDialogGoalRow(goal) {
    return buildGoalRow(goal, {
      onOpen: (goalId) => shared.openGoal(goalId),
      onMove: (goalId) => moveGoal(goalId, "todo"),
      canMove: (column) => column === "backlog" || column === "todo",
    });
  }

  // Move a goal (card) to a column via the card move endpoint.
  async function moveGoal(cardId, column) {
    try {
      await api.moveCard(cardId, column);
      setMessage("");
      await shared.refresh();
      if (shared.getSelectedFeature()) {
        const feature = await api.getFeature(shared.getSelectedFeature());
        renderGoals(feature);
      }
    } catch (err) {
      logClientError("feature dialog move goal", err);
      setMessage(err.message, "error");
    }
  }

  // The dialog's own buttons (close / edit / save / stop). The tab
  // switcher stays in board.js: it delegates to the pipeline module
  // (board-pipeline.js), which owns the tab state.
  function wire() {
    el.btnFeatureClose.addEventListener("click", close);
    el.btnFeatureEdit.addEventListener("click", toggleEdit);
    el.btnSaveFeature.addEventListener("click", saveEdit);
    el.btnFeatureStop.addEventListener("click", () => {
      if (shared.getSelectedFeature()) {
        shared.stopFeature(shared.getSelectedFeature());
      }
    });
    // The ask-agent action menu: board.js owns its instance and the
    // navigation callback; the dialog only wires the trigger button.
    if (deps.actionMenu) deps.actionMenu.wire();
  }

  return {
    open, close, render, renderGoals, moveGoal, wire,
  };
}
