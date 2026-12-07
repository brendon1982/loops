"use strict";

// RalphMan single page application.
// Talks to the local JSON API exposed by server.py.

const api = {
  async request(method, url, body) {
    const options = { method };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || ("HTTP " + response.status));
    }
    return data;
  },
  listGoals() { return api.request("GET", "/api/goals"); },
  getGoal(name) { return api.request("GET", "/api/goals/" + encodeURIComponent(name)); },
  createGoal(name, content) { return api.request("POST", "/api/goals", { name, content }); },
  saveGoal(name, payload) { return api.request("PUT", "/api/goals/" + encodeURIComponent(name), payload); },
  deleteGoal(name) { return api.request("DELETE", "/api/goals/" + encodeURIComponent(name)); },
  feederStatus() { return api.request("GET", "/api/feeder/status"); },
  feederLog(offset) { return api.request("GET", "/api/feeder/log?offset=" + offset); },
  startFeeder() { return api.request("POST", "/api/feeder/start"); },
  stopFeeder() { return api.request("DELETE", "/api/feeder/stop"); },
};

const state = {
  goals: [],
  selected: null,   // currently open file name (null = new/unsaved)
  logOffset: 0,
};

const el = {
  goalList: document.getElementById("goal-list"),
  editorPanel: document.getElementById("editor-panel"),
  editorTitle: document.getElementById("editor-title"),
  goalName: document.getElementById("goal-name"),
  goalContent: document.getElementById("goal-content"),
  editorMessage: document.getElementById("editor-message"),
  feederStatus: document.getElementById("feeder-status"),
  logOutput: document.getElementById("log-output"),
};

// ---------------------------------------------------------------- goals ---

async function refreshGoals() {
  const data = await api.listGoals();
  state.goals = data.goals;
  renderGoalList();
}

function renderGoalList() {
  el.goalList.innerHTML = "";
  if (state.goals.length === 0) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "No goal files. Click 'New Goal' to create one.";
    el.goalList.appendChild(li);
    return;
  }
  for (const goal of state.goals) {
    const li = document.createElement("li");
    if (goal.name === state.selected) li.classList.add("selected");
    const name = document.createElement("span");
    name.textContent = goal.name;
    const meta = document.createElement("span");
    meta.className = "meta";
    meta.textContent = formatSize(goal.size);
    li.appendChild(name);
    li.appendChild(meta);
    li.addEventListener("click", () => openGoal(goal.name));
    el.goalList.appendChild(li);
  }
}

function formatSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  return (bytes / 1024).toFixed(1) + " KB";
}

function openEditor(title, name, content) {
  // Use null (not "") for the "new goal" mode so saveGoal() can tell the
  // difference between creating a new file and editing/renaming one.
  state.selected = name || null;
  el.editorTitle.textContent = title;
  el.goalName.value = name;
  el.goalName.disabled = false;
  el.goalContent.value = content;
  setEditorMessage("");
  el.editorPanel.classList.remove("hidden");
  renderGoalList();
}

function closeEditor() {
  state.selected = null;
  el.editorPanel.classList.add("hidden");
  renderGoalList();
}

function setEditorMessage(text, isError) {
  el.editorMessage.textContent = text;
  el.editorMessage.classList.toggle("error", Boolean(isError));
}

async function openGoal(name) {
  try {
    const goal = await api.getGoal(name);
    openEditor("Edit Goal", goal.name, goal.content);
  } catch (err) {
    setEditorMessage(err.message, true);
  }
}

async function saveGoal() {
  const name = el.goalName.value.trim();
  const content = el.goalContent.value;
  try {
    if (state.selected === null) {
      if (!name) {
        setEditorMessage("Please enter a file name.", true);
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
    setEditorMessage("Saved.");
    await refreshGoals();
  } catch (err) {
    setEditorMessage(err.message, true);
  }
}

async function deleteGoal() {
  if (state.selected === null) return;
  if (!confirm("Delete '" + state.selected + "'?")) return;
  try {
    await api.deleteGoal(state.selected);
    closeEditor();
    await refreshGoals();
  } catch (err) {
    setEditorMessage(err.message, true);
  }
}

// --------------------------------------------------------------- feeder ---

async function refreshFeederStatus() {
  try {
    const data = await api.feederStatus();
    el.feederStatus.textContent = data.running ? "Feeder running" : "Feeder stopped";
    el.feederStatus.classList.toggle("running", data.running);
    el.feederStatus.classList.toggle("stopped", !data.running);
  } catch (err) {
    el.feederStatus.textContent = "Status unavailable";
  }
}

async function startFeeder() {
  try {
    const data = await api.startFeeder();
    setEditorMessage("");
    await refreshFeederStatus();
    appendLog(data.message + "\n");
  } catch (err) {
    appendLog(err.message + "\n");
  }
}

async function stopFeeder() {
  try {
    const data = await api.stopFeeder();
    await refreshFeederStatus();
    appendLog(data.message + "\n");
  } catch (err) {
    appendLog(err.message + "\n");
  }
}

// ------------------------------------------------------------------ log ---

async function pollLog() {
  try {
    const data = await api.feederLog(state.logOffset);
    state.logOffset = data.offset;
    if (data.text) appendLog(data.text);
  } catch (err) {
    // ignore transient log polling errors
  }
}

function appendLog(text) {
  el.logOutput.textContent += text;
  el.logOutput.scrollTop = el.logOutput.scrollHeight;
}

function clearLog() {
  el.logOutput.textContent = "";
  state.logOffset = 0;
}

// --------------------------------------------------------------- wiring ---

document.getElementById("btn-new").addEventListener("click", () => {
  openEditor("New Goal", "", "");
  el.goalName.disabled = false;
});
document.getElementById("btn-save").addEventListener("click", saveGoal);
document.getElementById("btn-delete").addEventListener("click", deleteGoal);
document.getElementById("btn-close").addEventListener("click", closeEditor);
document.getElementById("btn-start").addEventListener("click", startFeeder);
document.getElementById("btn-stop").addEventListener("click", stopFeeder);
document.getElementById("btn-clear-log").addEventListener("click", clearLog);

refreshGoals();
refreshFeederStatus();
pollLog();
setInterval(refreshGoals, 5000);
setInterval(refreshFeederStatus, 3000);
setInterval(pollLog, 2000);
