"use strict";

// Goals panel: list, open, create, rename, save and delete goal files.

// Template pre-populated in the goal text area when creating a new goal.
const NEW_GOAL_TEMPLATE = [
  "# Goal",
  "",
  "The goal",
  "",
  "## Acceptance criteria",
  "- ",
].join("\n");

function createGoalsModule(deps) {
  const { api, confirm: confirmFn } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    goalList: byId("goal-list"),
    editorPanel: byId("editor-panel"),
    editorTitle: byId("editor-title"),
    goalName: byId("goal-name"),
    goalContent: byId("goal-content"),
    editorMessage: byId("editor-message"),
    btnNew: byId("btn-new"),
    btnSave: byId("btn-save"),
    btnDelete: byId("btn-delete"),
    btnClose: byId("btn-close"),
  };

  const state = {
    goals: [],
    selected: null,   // currently open file name (null = new/unsaved)
  };

  async function refresh() {
    const data = await api.listGoals();
    state.goals = data.goals;
    render();
  }

  // Keyed rendering (dom.js renderList): the goal list is reconciled by
  // file name, so a re-render (refresh, opening the editor) updates the
  // existing items in place instead of rebuilding them.
  function render() {
    if (state.goals.length === 0) {
      clear(el.goalList);
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No goal files. Click 'New Goal' to create one.";
      el.goalList.appendChild(li);
      return;
    }
    renderList(el.goalList, state.goals, (goal) => goal.name,
      (goal) => buildGoalItem(goal));
  }

  // One goal list item: the item button with the file name and size.
  // Built once per file name; later renders call `update` to mutate the
  // node in place.
  function buildGoalItem(goal) {
    const li = document.createElement("li");
    li.dataset.goalName = goal.name;
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const button = document.createElement("button");
    button.type = "button";
    button.className = "item-button";
    const name = document.createElement("span");
    button.appendChild(name);
    const meta = document.createElement("span");
    meta.className = "meta";
    button.appendChild(meta);
    button.addEventListener("click", () => open(li.dataset.goalName));
    li.appendChild(button);

    function update(next) {
      li.classList.toggle("selected", next.name === state.selected);
      name.textContent = next.name;
      meta.textContent = formatSize(next.size);
    }

    update(goal);
    return { key: goal.name, node: li, update };
  }

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    return (bytes / 1024).toFixed(1) + " KB";
  }

  function openEditor(title, name, content) {
    // Use null (not "") for the "new goal" mode so save() can tell the
    // difference between creating a new file and editing/renaming one.
    state.selected = name || null;
    el.editorTitle.textContent = title;
    el.goalName.value = name;
    el.goalName.disabled = false;
    el.goalContent.value = content;
    setMessage("");
    el.editorPanel.hidden = false;
    render();
  }

  function closeEditor() {
    state.selected = null;
    el.editorPanel.hidden = true;
    render();
  }

  function setMessage(text, isError) {
    el.editorMessage.textContent = text;
    el.editorMessage.classList.toggle("error", Boolean(isError));
  }

  async function open(name) {
    try {
      const goal = await api.getGoal(name);
      openEditor("Edit Goal", goal.name, goal.content);
    } catch (err) {
      setMessage(err.message, true);
    }
  }

  async function save() {
    const name = el.goalName.value.trim();
    const content = el.goalContent.value;
    try {
      if (state.selected === null) {
        if (!name) {
          setMessage("Please enter a file name.", true);
          return;
        }
        await api.createGoal(name, content);
        state.selected = name;
        el.editorTitle.textContent = "Edit Goal";
      } else if (name !== state.selected) {
        await api.saveGoal(state.selected, { name });
        state.selected = name;
      } else {
        await api.saveGoal(state.selected, { content });
      }
      setMessage("Saved.");
      await refresh();
    } catch (err) {
      setMessage(err.message, true);
    }
  }

  async function remove() {
    if (state.selected === null) return;
    const ok = await confirmFn("Delete '" + state.selected + "'? This cannot be undone.");
    if (!ok) return;
    try {
      await api.deleteGoal(state.selected);
      closeEditor();
      await refresh();
    } catch (err) {
      setMessage(err.message, true);
    }
  }

  function wire() {
    el.btnNew.addEventListener("click", () => {
      openEditor("New Goal", "", NEW_GOAL_TEMPLATE);
      el.goalName.disabled = false;
    });
    el.btnSave.addEventListener("click", save);
    el.btnDelete.addEventListener("click", remove);
    el.btnClose.addEventListener("click", closeEditor);
  }

  return { refresh, render, open, save, remove, closeEditor, wire, state };
}

// Registration (registry.js): main.js constructs, wires and refreshes this
// module by iterating the registry; the goals view refreshes every 5s.
registerView("goals", createGoalsModule, {
  viewId: "goals-view",
  refresh: (mod) => mod.refresh(),
  intervals: [{ ms: 5000, run: (mod) => mod.refresh() }],
});
