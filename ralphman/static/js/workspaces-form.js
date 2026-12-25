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
//               state.formSnapshot are the form's own fields;
//               state.addMode is the add form's quick/full mode).
//   api        — the workspaces API client (same object workspaces.js
//                uses).
//   confirmFn  — the in-app confirmation dialogue (workspaces.js's deps).
//   buildField — the shell's labelled key/value field builder, used to
//                render the quick-add create's resolved values into
//                the resolved-values block.
// After a quick-add create the form stays open in a "created" state:
// the block shows the server-resolved values and a Done button
// returns to the list.
//   callbacks  — the shell functions the form drives: setMessage (the
//                active message span) and refresh (the registry refetch
//                after a successful save).

function createWorkspacesFormModule(deps) {
  const { el, state, api, confirm: confirmFn, buildField, callbacks } = deps;

  // True while the form shows a completed quick-add create (the
  // "created" state): the resolved-values block holds the values,
  // the fields are inert, and the only exits (Done/Escape) skip the
  // unsaved-changes confirmation.
  let formCreated = false;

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

  // -- add modes ----------------------------------------------------------------

  // The add form's two modes: "quick" (the default — name + workspace
  // folder only; the server derives the data dir and port) and "full"
  // (the complete field set). Edit mode has no mode choice: it always
  // shows the full field set.
  function isQuickAdd() {
    return state.form === NEW_FORM && state.addMode !== "full";
  }

  // Switch the add form's mode. The field ELEMENTS are shared across
  // modes (only their containers toggle visibility), so switching
  // never loses typed values. The directory label is reworded per
  // mode: "Workspace folder" in quick mode, "Workspace directory"
  // elsewhere.
  function setAddMode(mode) {
    state.addMode = mode === "full" ? "full" : "quick";
    updateAddModeVisibility();
  }

  // Apply state.addMode to the DOM: the mode switch is add-mode only
  // and the advanced containers toggle on mode. The resolved-values
  // block resets on every mode change: its content only ever describes
  // a completed create, which is always behind us once a mode switch
  // happens (the create's Done/exit closes the form).
  function updateAddModeVisibility() {
    const isAdd = state.form === NEW_FORM;
    const quick = isQuickAdd();
    if (el.addModeSwitch) {
      el.addModeSwitch.hidden = !isAdd;
      if (el.modeQuick) {
        el.modeQuick.setAttribute("aria-pressed", String(quick));
        el.modeQuick.classList.toggle("active", quick);
      }
      if (el.modeFull) {
        el.modeFull.setAttribute("aria-pressed", String(!quick));
        el.modeFull.classList.toggle("active", !quick);
      }
    }
    if (el.fullControls) el.fullControls.hidden = quick;
    if (el.identityFull) el.identityFull.hidden = quick;
    clearResolved();
  }

  // Clear the resolved-values block and hide it.
  function clearResolved() {
    if (el.resolved) el.resolved.textContent = "";
    if (el.resolved) el.resolved.hidden = true;
  }

  // Leave the "created" state and return the form elements to a fresh
  // add/edit: every field re-enabled, the save button back to Add/Save,
  // Cancel visible. The disclosure content is cleared by the next
  // openForm/mode change, not here. A field is a <stylized-field>, so
  // its host carries the disabled flag (the form's own read-back) and
  // the inner control must be disabled too (the browser's actual
  // interaction surface).
  function exitCreatedState() {
    for (const field of FORM_FIELDS) {
      if (field.el()) field.el().disabled = false;
      if (field.control()) field.control().disabled = false;
    }
    el.save.disabled = false;
    if (el.cancel) el.cancel.hidden = false;
    formCreated = false;
  }

  // Render the create response's server-resolved values (data dir,
  // port) as labelled field rows. The block shows directly in the
  // "created" state — no disclosure wrapper: the values are the
  // result of the create, readable without any click.
  function renderResolved(entry) {
    if (!el.resolved) return;
    el.resolved.textContent = "";
    el.resolved.appendChild(
      buildField("Data directory",
        (entry && entry.data_dir) || ""));
    el.resolved.appendChild(
      buildField("Port", String((entry && entry.port) || "")));
    el.resolved.hidden = false;
  }

  // The add form's suggestion pass: once the workspace directory has a
  // value, an empty data-dir field takes "<workspace directory>\\data"
  // and an empty port field takes a free port. Runs on the directory
  // field's change and blur; both entry points funnel through here.
  // Skipped in quick-add mode: the fields it fills are hidden and the
  // server derives them.
  function applyAddSuggestions() {
    if (state.form !== NEW_FORM || isQuickAdd()) return;
    const dir = el.workspaceDirectory.value.trim();
    if (!dir) return;
    fillIfEmpty(el.dataDir, suggestDataDir(dir));
    fillIfEmpty(el.port, suggestPort());
  }

  function openForm(mode, entry) {
    state.form = mode;
    // A fresh form is never a completed create: reset the created-state
    // chrome (disabled fields, Done label, hidden Cancel) before filling
    // the fields with this mode's values.
    exitCreatedState();
    // The form is its own screen: it replaces the list screen while
    // open, so the list neither shifts nor reflows underneath it.
    el.formView.hidden = false;
    if (el.listScreen) el.listScreen.hidden = true;
    el.form.hidden = false;
    // The form opens with an EMPTY message line (the shell's
    // setMessage blanks both spans; the form's is now the visible
    // one), so no message survives into a freshly opened form.
    callbacks.setMessage("");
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
      // A fresh add always opens in quick mode: the mode switch is
      // reset to quick (clearing and collapsing the disclosure).
      setAddMode("quick");
      el.name.value = "";
      el.workspaceDirectory.value = "";
      el.dataDir.value = "";
      el.worktreeRoot.value = "";
      el.distDir.value = "";
      el.launchCommand.value = "";
      el.port.value = "";
      el.save.textContent = "Add";
      applyFormBaselines();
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
      // Edit mode has no mode choice: setAddMode's visibility pass
      // hides the switch, shows the full field set (isQuickAdd is
      // false outside the add form) and resets the disclosure.
      setAddMode("quick");
      applyFormBaselines();
    }
  }

  // Drive each field's modified marker from its baseline: the value
  // write above lands first (the component re-evaluates on write),
  // then setBaseline stores the snapshot value and re-evaluates in the
  // same step, so the form opens unmarked whether the values arrived
  // blank (add) or prefilled (edit). From here on the component's own
  // input/change listeners keep the marker in sync with the user's
  // edits — no manual diffing.
  function applyFormBaselines() {
    for (const field of FORM_FIELDS) {
      field.el().setBaseline(state.formSnapshot[field.key]);
    }
  }

  // -- unsaved-change tracking ------------------------------------------------

  // The tracked form fields: their <stylized-field> elements plus the
  // snapshot keys that hold the baseline values
  // (state.formSnapshot). control() is the field's inner control
  // element (the component's `control` accessor) — the surface the
  // form's own listeners attach to and the created state disables.
  const FORM_FIELDS = [
    { key: "name", el: () => el.name, control: () => el.name.control },
    { key: "workspaceDirectory", el: () => el.workspaceDirectory,
      control: () => el.workspaceDirectory.control },
    { key: "dataDir", el: () => el.dataDir,
      control: () => el.dataDir.control },
    { key: "worktreeRoot", el: () => el.worktreeRoot,
      control: () => el.worktreeRoot.control },
    { key: "distDir", el: () => el.distDir,
      control: () => el.distDir.control },
    { key: "launchCommand", el: () => el.launchCommand,
      control: () => el.launchCommand.control },
    { key: "port", el: () => el.port, control: () => el.port.control },
  ];

  // True while any tracked field differs from its baseline snapshot.
  // The "created" state is never dirty: the form shows the finished
  // create's result (its fields are disabled), and its exits go
  // straight back to the list.
  function formIsDirty() {
    if (formCreated) return false;
    if (state.form == null || !state.formSnapshot) return false;
    return FORM_FIELDS.some((field) =>
      field.el().value !== state.formSnapshot[field.key]);
  }

  // Close the form, confirming first when there are unsaved changes
  // (the deps' in-app confirmation): Cancel and Escape funnel through
  // here. A declined confirm leaves the form open. The "created" state
  // is never dirty (formIsDirty short-circuits), so its Done button
  // closes without a confirmation.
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
    // Focus the name field's control when it exists (the browser's
    // real interaction surface); the host fallback keeps the pre-
    // migration harness behavior.
    if (el.name.control) el.name.control.focus();
    else el.name.focus();
  }

  function openEditForm(entry) {
    openForm(entry.id, entry);
  }

  function closeForm(message) {
    state.form = null;
    // Leaving the "created" state: the next open re-enables everything
    // (openForm also resets, but the flag must not survive the close).
    if (formCreated) exitCreatedState();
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
    // Quick add validates only name + workspace folder: the
    // full-control fields are hidden and the server derives them, so
    // their values must never block the create.
    if (isQuickAdd()) return "";    const dataDir = el.dataDir.value.trim();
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
    // Quick add posts ONLY name + workspace_directory: the server
    // derives the data dir and port (the create response carries the
    // resolved values for the resolved-values block).
    if (isQuickAdd()) {
      return {
        name: el.name.value.trim(),
        workspace_directory: el.workspaceDirectory.value.trim(),
      };
    }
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
    // In the "created" state the form is a result screen, not an
    // input: a submit (Enter/Done) just closes it — no re-create.
    if (formCreated) {
      closeForm();
      return;
    }
    const problem = validateForm();
    if (problem) {
      callbacks.setMessage(problem, true);
      return;
    }
    const payload = collectForm();
    // Capture the quick-add mode BEFORE the request: the created-state
    // and its resolved-values block depend on it.
    const quick = isQuickAdd();
    let created = null;
    try {
      if (state.form === NEW_FORM) {
        created = await api.createWorkspace(payload);
      } else {
        await api.updateWorkspace(state.form, payload);
      }
    } catch (err) {
      callbacks.setMessage(err.message, true);
      return;
    }
    // Capture the mode BEFORE closing: closeForm() resets state.form,
    // so the success line (full add mode only) must be decided while
    // the mode is still known.
    const isAdd = state.form === NEW_FORM;
    if (quick) {
      // The quick-add create keeps the user on the form screen in a
      // "created" state: the resolved data dir and port render into
      // the resolved-values block so they are actually readable, and
      // Done returns to the list.
      enterCreatedState(created);
    } else {
      closeForm();
    }
    // Refresh FIRST of the confirmation line: refresh() ends with
    // setMessage("") on success, so the line is set after the refresh
    // instead of racing it. In the quick path the form screen is
    // still visible, so setMessage targets the form's own message
    // span; the full-add line goes through domSetMessage directly on
    // the list span (the form screen just closed).
    await callbacks.refresh();
    if (quick) {
      callbacks.setMessage("Workspace \"" + payload.name +
        "\" added. The server resolved the data directory and port.");
    } else if (isAdd) {
      domSetMessage(el.message, "Workspace \"" + payload.name +
        "\" added.");
    }
  }

  // Put the form into the quick-add create's "created" state: the
  // resolved data dir and port render into the resolved-values block
  // (readable without any click), the fields go inert, and the save
  // button becomes "Done" — the single action that
  // returns to the list (the title/back affordance works too).
  // The add-mode switch retires with the input form: it has no role
  // on a result screen, and the next open restores it.
  function enterCreatedState(entry) {
    formCreated = true;
    el.formTitle.textContent = "Workspace added";
    el.formContext.hidden = true;
    renderResolved(entry);
    if (el.addModeSwitch) el.addModeSwitch.hidden = true;
    for (const field of FORM_FIELDS) {
      if (field.el()) field.el().disabled = true;
      if (field.control()) field.control().disabled = true;
    }
    el.save.textContent = "Done";
    el.save.disabled = false;
    if (el.cancel) el.cancel.hidden = true;
  }

  return { NEW_FORM, FORM_FIELDS, suggestDataDir, suggestPort,
           applyAddSuggestions, formIsDirty,
           cancelForm, onFormKeydown, openAddForm, openEditForm,
           closeForm, validateForm, collectForm, submitForm,
           isQuickAdd, setAddMode, updateAddModeVisibility };
}
