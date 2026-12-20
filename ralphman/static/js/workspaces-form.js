"use strict";

// The workspaces add/edit form screen: the form open/close/submit
// lifecycle, unsaved-change tracking (the modified markers and the
// discard confirmation), the client-side validation, the add-mode
// suggestions and the payload collection. Extracted from workspaces.js
// so the shell keeps the list screen, the status fetch, the supervision
// actions and the wiring. Loaded before workspaces.js in
// control_foot.html / the tests' explicit file list (control-plane
// only, like workspaces.js itself).
//
// Closure dependencies are explicit (createWorkspacesFormModule(deps)):
//   el, state — the shell's element map and module state (state.form /
//               state.formSnapshot are the form's own fields).
//   api        — the workspaces API client (same object workspaces.js
//                uses).
//   confirmFn  — the in-app confirmation dialogue (workspaces.js's deps).
//   callbacks  — the shell functions the form drives: setMessage (the
//                active message span) and refresh (the registry refetch
//                after a successful save).

function createWorkspacesFormModule(deps) {
  const { el, state, api, confirm: confirmFn, callbacks } = deps;

  // The sentinel mode for a fresh create; an entry id is edit mode.
  const NEW_FORM = "__new__";

  // The add form's suggested defaults: the first port to scan when no
  // existing entry claims it, and the upper bound (never crossed).
  const PORT_SCAN_BASE = 8000;
  const PORT_SCAN_LIMIT = 65535;

  // A suggested data directory for one workspace directory: a "data"
  // segment appended with the directory's own separator ("\\" or "/"),
  // or "\\data" when the directory carries no separator (a drive root
  // like "C:" must stay an absolute path).
  function suggestDataDir(workspaceDirectory) {
    const trimmed = (workspaceDirectory || "").trim();
    const dir = trimmed.replace(/[\\/]+$/, "");
    if (!dir) return "";
    // A trailing separator carries the user's own style forward;
    // without one, the default Windows separator keeps "C:\\ws\\x" ->
    // "C:\\ws\\x\\data" absolute on every platform.
    const trailing = /[\\/]$/.test(trimmed) ? trimmed.slice(-1) : "\\";
    return dir + trailing + "data";
  }

  // A free port suggestion: the smallest port at or above the base that
  // no registry entry claims. Existing entries' ports are the taken
  // set; the scan is bounded so a pathological registry cannot loop.
  function suggestPort() {
    const taken = new Set(state.entries
      .map((entry) => Number(entry && entry.port))
      .filter((port) => Number.isInteger(port)));
    for (let port = PORT_SCAN_BASE; port <= PORT_SCAN_LIMIT; port += 1) {
      if (!taken.has(port)) return String(port);
    }
    return "";
  }

  // Fill one EMPTY field with a suggestion: suggestions are a starting
  // point only — user input is never overwritten, and the field's own
  // content always wins.
  function fillIfEmpty(field, value) {
    if (!value || String(field.value).trim()) return;
    field.value = value;
  }

  // The add form's suggestion pass: once the workspace directory has a
  // value, an empty data-dir field takes "<workspace directory>\\data"
  // and an empty port field takes a free port. Runs on the directory
  // field's change and blur; both entry points funnel through here.
  function applyAddSuggestions() {
    if (state.form !== NEW_FORM) return;
    const dir = el.workspaceDirectory.value.trim();
    if (!dir) return;
    fillIfEmpty(el.dataDir, suggestDataDir(dir));
    fillIfEmpty(el.port, suggestPort());
  }

  function openForm(mode, entry) {
    state.form = mode;
    // The form is its own screen: it replaces the list screen while
    // open, so the list neither shifts nor reflows underneath it.
    el.formView.hidden = false;
    if (el.listScreen) el.listScreen.hidden = true;
    el.form.hidden = false;
    // The snapshot is the modified-marker baseline: a field is marked
    // when its value differs from this snapshot (edit: the entry being
    // edited; add: blank fields).
    if (mode === NEW_FORM) {
      state.formSnapshot = {
        name: "", workspaceDirectory: "", dataDir: "",
        worktreeRoot: "", distDir: "", launchCommand: "", port: "",
      };
      el.formTitle.textContent = "Add workspace";
      el.formContext.textContent = "";
      el.formContext.hidden = true;
      el.name.value = "";
      el.workspaceDirectory.value = "";
      el.dataDir.value = "";
      el.worktreeRoot.value = "";
      el.distDir.value = "";
      el.launchCommand.value = "";
      el.port.value = "";
      el.save.textContent = "Add";
    } else {
      state.formSnapshot = {
        name: entry.name,
        workspaceDirectory: entry.workspace_directory,
        dataDir: entry.data_dir,
        worktreeRoot: entry.worktree_root || "",
        distDir: entry.dist_dir || "",
        launchCommand: entry.launch_command || "",
        port: String(entry.port),
      };
      // The title names the workspace being edited, and the context
      // line reminds what is safe to change: the start-time fields
      // (directories, launch command, port) affect how the workspace
      // starts, so they typically need a restart to take effect.
      el.formTitle.textContent = "Edit " + entry.name;
      el.formContext.textContent =
        "Editing \"" + entry.name + "\": name is a label and can be "
        + "changed freely. The workspace directory, dist directory, "
        + "launch command and port affect how the workspace starts — "
        + "a restart may be needed for them to take effect.";
      el.formContext.hidden = false;
      el.name.value = entry.name;
      el.workspaceDirectory.value = entry.workspace_directory;
      el.dataDir.value = entry.data_dir;
      el.worktreeRoot.value = entry.worktree_root || "";
      el.distDir.value = entry.dist_dir || "";
      el.launchCommand.value = entry.launch_command || "";
      el.port.value = String(entry.port);
      el.save.textContent = "Save";
    }
    updateModifiedMarks();
  }

  // -- unsaved-change tracking ------------------------------------------------

  // The tracked form fields: their elements plus the snapshot keys that
  // hold the baseline values (state.formSnapshot).
  const FORM_FIELDS = [
    { key: "name", el: () => el.name },
    { key: "workspaceDirectory", el: () => el.workspaceDirectory },
    { key: "dataDir", el: () => el.dataDir },
    { key: "worktreeRoot", el: () => el.worktreeRoot },
    { key: "distDir", el: () => el.distDir },
    { key: "launchCommand", el: () => el.launchCommand },
    { key: "port", el: () => el.port },
  ];

  // True while any tracked field differs from its baseline snapshot.
  function formIsDirty() {
    if (state.form == null || !state.formSnapshot) return false;
    return FORM_FIELDS.some((field) =>
      field.el().value !== state.formSnapshot[field.key]);
  }

  // Mark each field whose value differs from the snapshot with the
  // "modified" class (the settings-form modified pattern: the outline
  // lands on the input and the "• modified" suffix on its hint — see
  // workspace.css). Runs on input and on open; the snapshot is the
  // entry being edited (edit mode) or the blank fields (add mode).
  function updateModifiedMarks() {
    const snapshot = state.formSnapshot;
    for (const field of FORM_FIELDS) {
      const node = field.el();
      const dirty = Boolean(snapshot)
        && node.value !== snapshot[field.key];
      node.classList.toggle("modified", dirty);
    }
  }

  // Close the form, confirming first when there are unsaved changes
  // (the deps' in-app confirmation): Cancel and Escape funnel through
  // here. A declined confirm leaves the form open.
  async function cancelForm() {
    if (formIsDirty()) {
      const ok = await confirmFn("Discard unsaved changes?\n"
        + "The form's edits will be lost.");
      if (!ok) return;
    }
    closeForm();
  }

  // The Escape-key contract: closes the form only when there are no
  // unsaved changes. With changes pending the user must decide
  // explicitly through Cancel (which confirms before discarding).
  function onFormKeydown(event) {
    if (!event || event.key !== "Escape") return;
    if (state.form == null || el.form.hidden) return;
    if (formIsDirty()) return;
    closeForm();
  }

  function openAddForm() {
    openForm(NEW_FORM, null);
    el.name.focus();
  }

  function openEditForm(entry) {
    openForm(entry.id, entry);
  }

  function closeForm(message) {
    state.form = null;
    el.form.hidden = true;
    // Back to the list screen; the message (e.g. the add success
    // line) belongs to the list panel's header.
    el.formView.hidden = true;
    if (el.listScreen) el.listScreen.hidden = false;
    callbacks.setMessage(message || "");
  }

  // Client-side validation mirroring the server's rules: a name and
  // both directories are required, the directories must be absolute
  // paths, and the port must be an integer.
  function validateForm() {
    const name = el.name.value.trim();
    if (!name) return "Name must not be empty.";
    const workspaceDirectory = el.workspaceDirectory.value.trim();
    if (!workspaceDirectory) return "Workspace directory must not be empty.";
    if (!/^\//.test(workspaceDirectory) && !/^[A-Za-z]:/.test(workspaceDirectory)) {
      return "Workspace directory must be an absolute path.";
    }
    const dataDir = el.dataDir.value.trim();
    if (!dataDir) return "Data directory must not be empty.";
    if (!/^\//.test(dataDir) && !/^[A-Za-z]:/.test(dataDir)) {
      return "Data directory must be an absolute path.";
    }
    const distDir = el.distDir.value.trim();
    if (distDir && !/^\//.test(distDir) && !/^[A-Za-z]:/.test(distDir)) {
      return "Dist directory must be an absolute path.";
    }
    if (el.launchCommand.value.includes('"')) {
      return "Launch command must not contain double-quote characters.";
    }
    const port = Number(el.port.value);
    if (!Number.isInteger(port)) return "Port must be an integer.";
    return "";
  }

  function collectForm() {
    const payload = {
      name: el.name.value.trim(),
      workspace_directory: el.workspaceDirectory.value.trim(),
      data_dir: el.dataDir.value.trim(),
      port: Number(el.port.value),
    };
    // The worktree root is optional; an empty string disables it on
    // update (the store's rule) and is simply omitted on create.
    const worktreeRoot = el.worktreeRoot.value.trim();
    if (worktreeRoot || state.form !== NEW_FORM) {
      payload.worktree_root = worktreeRoot;
    }
    // Same rule for the optional dist location and launch command:
    // omitted on a fresh create when unset, sent (possibly "" to clear)
    // on update.
    const distDir = el.distDir.value.trim();
    if (distDir || state.form !== NEW_FORM) {
      payload.dist_dir = distDir;
    }
    const launchCommand = el.launchCommand.value.trim();
    if (launchCommand || state.form !== NEW_FORM) {
      payload.launch_command = launchCommand;
    }
    return payload;
  }

  async function submitForm() {
    const problem = validateForm();
    if (problem) {
      callbacks.setMessage(problem, true);
      return;
    }
    const payload = collectForm();
    try {
      if (state.form === NEW_FORM) {
        await api.createWorkspace(payload);
      } else {
        await api.updateWorkspace(state.form, payload);
      }
    } catch (err) {
      callbacks.setMessage(err.message, true);
      return;
    }
    // Capture the mode BEFORE closing: closeForm() resets state.form,
    // so the success line (add mode only) must be decided while the
    // mode is still known.
    const isAdd = state.form === NEW_FORM;
    closeForm();
    await callbacks.refresh();
    // The confirmation survives the refresh it announces: refresh()
    // ends with setMessage("") on success, so the line is set after
    // the refresh instead of racing it. It goes through domSetMessage
    // directly: unlike setMessage, it must NOT force the form open —
    // the add form was just closed by closeForm().
    if (isAdd) {
      domSetMessage(el.message, "Workspace \"" + payload.name + "\" added.");
    }
  }

  return { NEW_FORM, FORM_FIELDS, suggestDataDir, suggestPort,
           applyAddSuggestions, formIsDirty, updateModifiedMarks,
           cancelForm, onFormKeydown, openAddForm, openEditForm,
           closeForm, validateForm, collectForm, submitForm };
}
