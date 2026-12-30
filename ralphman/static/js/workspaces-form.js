"use strict";

// The workspaces add/edit form screen: the open/close/submit lifecycle,
// unsaved-change tracking, the validation failure surfaces (toast +
// field error + status line; the rules live in
// workspaces-form-validation.js), the add-mode suggestions and the
// payload collection. Extracted from workspaces.js so the shell keeps
// the list screen, the status fetch, the supervision actions and the
// wiring. Loaded before workspaces.js in control_foot.html.
//
// A successful create or update closes the form and lands back on the
// list screen; the outcome is reported by the shell's refresh + status
// line. There is no post-create result state: the server-derived data
// directory and port live in the refreshed list row.
//
// Closure dependencies are explicit (createWorkspacesFormModule(deps)):
//   el, state — the shell's element map and module state (state.form /
//               state.formSnapshot are the form's own fields;
//               state.addMode is the add form's quick/full mode).
//   api        — the workspaces API client.
//   confirmFn  — the in-app confirmation dialogue.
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
  // segment appended with the directory's own separator, or "\\data"
  // when it carries none (a drive root like "C:" must stay absolute).
  function suggestDataDir(workspaceDirectory) {
    const trimmed = (workspaceDirectory || "").trim();
    const dir = trimmed.replace(/[\\/]+$/, "");
    if (!dir) return "";
    // A trailing separator carries the user's own style forward; the
    // Windows default keeps "C:\\ws\\x" -> "C:\\ws\\x\\data" absolute.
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

  // Fill one EMPTY field with a suggestion: user input is never
  // overwritten — the field's own content always wins.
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
  // and the advanced containers toggle on mode.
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
  }

  // The add form's suggestion pass: once the workspace directory has a
  // value, an empty data-dir field takes "<workspace directory>\\data"
  // and an empty port field takes a free port. Runs on the directory
  // field's change and blur. Skipped in quick-add mode: the fields it
  // fills are hidden and the server derives them.
  function applyAddSuggestions() {
    if (state.form !== NEW_FORM || isQuickAdd()) return;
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
    // Open with an EMPTY message line: no message survives into a
    // freshly opened form.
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
        + "launch command and port affect how the workspace starts, "
        + "so a restart may be needed for them to take effect.";
      el.formContext.hidden = false;
      el.name.value = entry.name;
      el.workspaceDirectory.value = entry.workspace_directory;
      el.dataDir.value = entry.data_dir;
      el.worktreeRoot.value = entry.worktree_root || "";
      el.distDir.value = entry.dist_dir || "";
      el.launchCommand.value = entry.launch_command || "";
      el.port.value = String(entry.port);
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
  // form's own listeners attach to.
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
    // Focus the name field's control when it exists (the browser's
    // real interaction surface); the host fallback keeps the pre-
    // migration harness behavior.
    if (el.name.control) el.name.control.focus();
    else el.name.focus();
  }

  function openEditForm(entry) {
    openForm(entry.id, entry);
  }

  // True while any tracked field differs from its baseline snapshot.
  function formIsDirty() {
    if (state.form == null || !state.formSnapshot) return false;
    return FORM_FIELDS.some((field) =>
      field.el().value !== state.formSnapshot[field.key]);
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

  // The first validation problem as { key, message } (key = the
  // offending field's FORM_FIELDS key), or null when valid. The rules
  // live in workspaces-form-validation.js.
  function findFormProblem() {
    return findWorkspaceFormProblem({
      name: el.name.value.trim(),
      workspaceDirectory: el.workspaceDirectory.value.trim(),
      dataDir: el.dataDir.value.trim(),
      distDir: el.distDir.value.trim(),
      launchCommand: el.launchCommand.value, port: el.port.value,
      quick: isQuickAdd(),
    });
  }

  // The field-level answer to a failure: clear every field's error
  // state (a re-submit marks only the current offender), mark the
  // offender, scroll it into view and focus its control. An unknown
  // key falls back to the status line alone.
  function markProblem(problem) {
    for (const field of FORM_FIELDS) {
      if (field.el() && typeof field.el().clearError === "function") {
        field.el().clearError();
      }
    }
    const field = problem && problem.key
      ? FORM_FIELDS.find((f) => f.key === problem.key) : null;
    if (!field || typeof field.el().setError !== "function") return;
    field.el().setError(problem.message);
    if (typeof field.el().scrollIntoView === "function") {
      field.el().scrollIntoView({ block: "center" });
    }
    if (field.control() && typeof field.control().focus === "function") {
      field.control().focus();
    }
  }

  function collectForm() {
    // Quick add posts ONLY name + workspace_directory: the server
    // derives the data dir and port.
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
    const problem = findFormProblem();
    if (problem) {
      // Three channels: toast, field error + focus, status line.
      toast(problem.message, "error");
      markProblem(problem);
      callbacks.setMessage(problem.message, true);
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
      // Toast is primary; the line is the per-surface secondary.
      toast(err.message, "error");
      callbacks.setMessage(err.message, true);
      return;
    }
    // A successful save clears every field error (a mark from an
    // earlier failed submit must not survive into the next open).
    for (const field of FORM_FIELDS) {
      if (field.el()) field.el().clearError();
    }
    // Capture the mode BEFORE closing: closeForm() resets state.form,
    // so the success line (create only) must be decided while the mode
    // is still known. The form closes either way: there is no
    // post-create result screen — the refreshed list row carries the
    // server-derived data directory and port.
    const isAdd = state.form === NEW_FORM;
    closeForm();
    // Refresh FIRST of the confirmation line: refresh() ends with
    // setMessage("") on success, so the line is set after the refresh
    // instead of racing it. The form screen is already closed, so the
    // write lands on the list panel's span directly.
    await callbacks.refresh();
    if (isAdd) {
      domSetMessage(el.message, "Workspace \"" + payload.name +
        "\" added.");
      // The confirmation channel is the toast (docs/error-surfacing.md
      // rule 3): the outcome of a create is the point of it.
      toast("Workspace \"" + payload.name + "\" added.", "success");
    } else {
      toast("Workspace saved.", "success");
    }
  }

  return { NEW_FORM, FORM_FIELDS, suggestDataDir, suggestPort,
           applyAddSuggestions, formIsDirty,
           cancelForm, onFormKeydown, openAddForm, openEditForm,
           closeForm, findFormProblem, collectForm, submitForm,
           isQuickAdd, setAddMode, updateAddModeVisibility };
}
