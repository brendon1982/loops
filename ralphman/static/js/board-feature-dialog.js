"use strict";

// The feature dialog (goal 60): everything the dialog renders and
// mutates — the title/description blocks, the inline edit form, the
// goal list (one row per goal with Open/Move actions) and the dialog
// buttons (close / edit / save / stop). Extracted from board.js so the
// board module keeps only the board rendering, the pipeline section
// wiring and the system controls.
//
// The pipeline section, the history tab and the tab switcher live in
// board-pipeline.js (goal 59); this module delegates to it through the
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
//   boardHelpers — the shared builders board.js passes in:
//             { setMessage }. board-helpers.js provides it; textNode,
//             clear and renderList are globals from board-helpers.js /
//             dom.js.

function createFeatureDialogModule(deps) {
  const { api, el, shared, pipeline, boardHelpers } = deps;
  const { setMessage } = boardHelpers;

  // Goal columns, in board order (mirrors board.COLUMNS). Used to label
  // the dialog goal rows.
  const GOAL_COLUMN_LABELS = {
    backlog: "backlog", todo: "todo", wip: "wip",
    done: "done", failed: "failed",
  };

  // Dialog-local state (goal 60): the edit-form flag. `selectedFeature`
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
      setMessage(err.message, "error");
    }
  }

  function close() {
    shared.setSelectedFeature(null);
    state.editingFeature = false;
    pipeline.reset();
    if (el.featureDialog) el.featureDialog.toggleAttribute("hidden", true);
    // Back to the board channel (the feature channel is gone).
    shared.attachStreams();
  }

  function render(feature) {
    if (!el.featureDialog) return;
    el.featureDialog.toggleAttribute("hidden", false);
    el.featureDialogTitle.textContent = feature.title || "Feature";
    // The Stop button shows while the feature's loop is in flight.
    const system = shared.getSystem();
    const inFlight = feature.status === "running"
      && system.running
      && system.currentFeatureId === feature.id;
    el.btnFeatureStop.toggleAttribute("hidden", !inFlight);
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
      el.featureDescription.toggleAttribute("hidden", true);
      return;
    }
    el.featureDescription.appendChild(
      textNode("board-feature-description-text", text));
    el.featureDescription.toggleAttribute("hidden", false);
  }

  function renderEditForm(feature) {
    el.featureEditForm.toggleAttribute("hidden", !state.editingFeature);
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
      setMessage(err.message, "error");
    }
  }

  // The goal list inside the feature dialog: one row per goal with
  // per-goal actions (open the goal dialog, move). Keyed by goal id so
  // rows survive re-renders (the dialog re-renders on every refresh).
  function renderGoals(feature) {
    const cards = feature.cards || [];
    if (cards.length === 0) {
      clear(el.featureGoals);
      el.featureGoals.appendChild(textNode("board-history-empty",
        "No goals yet. Ask the chat bot to create some."));
      return;
    }
    renderList(el.featureGoals, cards, (goal) => goal.id,
      (goal) => buildGoalRow(goal));
  }

  // One dialog goal row: the nested-row content plus the Open/Move
  // buttons. Built once per goal id; `update` mutates it in place.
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
    // Open the goal dialog.
    const openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "board-goal-open";
    openButton.textContent = "Open";
    openButton.addEventListener("click", (event) => {
      event.stopPropagation();
      shared.openGoal(row.dataset.goalId);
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
      await shared.refresh();
      if (shared.getSelectedFeature()) {
        const feature = await api.getFeature(shared.getSelectedFeature());
        renderGoals(feature);
      }
    } catch (err) {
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
  }

  return {
    open, close, render, renderGoals, moveGoal, wire,
  };
}
