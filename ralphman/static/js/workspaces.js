"use strict";

// Workspaces view: the control plane's switcher — the single place
// where a user sees every workspace on the machine, its status, and
// manages it (add / edit / delete / start / stop). Deliberately NOT a
// board/chats view: each workspace server serves its own full UI, and
// this screen's whole job is getting the user into the right instance
// (a running row navigates to that workspace's UI on its port) or into
// supervision. Control-plane only: the workspace server's page does
// not load this module and its nav has no Workspaces button.
//
// Data flow: one refresh fetches /api/workspaces (the registry list)
// and the per-instance status endpoints together; the list is keyed by
// entry id (dom.js renderList), so a re-render updates rows in place.
// Destructive actions (delete, stop) confirm through the in-app
// confirmation dialogue first. The control plane's refusal to delete a
// workspace whose instance is running (409) is surfaced verbatim.
//
// Screens: the add/edit form is its OWN screen (#workspace-form-view,
// a sibling section) that replaces the list screen while open, so the
// list never shifts; openForm/closeForm toggle the two containers.

// The status the rows show before the fetch lands (or after a failed
// one): "unknown" renders with the neutral badge class.
const WORKSPACE_STATUS_UNKNOWN = "unknown";

// "http://<host>:<port>" for one entry's server UI. The port comes
// from the status payload when present (the server's bound port), else
// from the registry entry.
function workspaceServerUrl(entry, status) {
  const port = (status && status.port) || (entry && entry.port);
  if (!port) return "";
  const host = (typeof location !== "undefined" && location.hostname && location.hostname !== "")
    ? location.hostname : "127.0.0.1";
  return "http://" + host + ":" + port;
}

function createWorkspacesModule(deps) {
  const { api, confirm: confirmFn } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    list: byId("workspaces-list"),
    listScreen: byId("workspaces-list-screen"),
    formView: byId("workspace-form-view"),
    add: byId("btn-add-workspace"),
    back: byId("btn-workspace-back"),
    form: byId("workspace-form"),
    formTitle: byId("workspace-form-title"),
    formContext: byId("workspace-form-context"),
    name: byId("workspace-name"),
    workspaceDirectory: byId("workspace-directory"),
    dataDir: byId("workspace-data-dir"),
    worktreeRoot: byId("workspace-worktree-root"),
    distDir: byId("workspace-dist-dir"),
    launchCommand: byId("workspace-launch-command"),
    port: byId("workspace-port"),
    save: byId("btn-workspace-save"),
    cancel: byId("btn-workspace-cancel"),
    message: byId("workspaces-message"),
    formMessage: byId("workspace-form-message"),
  };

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

  // The navigation seam: window.location is not always available (the
  // JS test context provides only a window.open recorder), so the
  // assign goes through a guard the tests can drive.
  function navigateTo(url) {
    if (url && typeof window !== "undefined" && window.location
        && typeof window.location.assign === "function") {
      window.location.assign(url);
    }
  }

  // Registry entries and instance statuses, keyed by entry id. The
  // form edits one entry at a time: null = closed, an entry id = edit,
  // the NEW sentinel = create.
  const NEW_FORM = "__new__";
  const state = {
    entries: [],
    statuses: {},
    form: null,
    loaded: false,
    // The open form's baseline values (see FORM_FIELDS / updateModifiedMarks):
    // null while the form is closed, the entry's values in edit mode,
    // blank fields in add mode.
    formSnapshot: null,
  };

  // The visible message span: the form screen carries its own header
  // message area, so validation/action messages surface there while
  // the form is open and in the list panel otherwise.
  function activeMessageSpan() {
    return el.formView && !el.formView.hidden
      ? el.formMessage : el.message;
  }

  function setMessage(text, isError) {
    domSetMessage(activeMessageSpan(), text,
      isError ? "error" : undefined);
  }

  // -- rendering ---------------------------------------------------------

  function render() {
    clear(el.list);
    if (!state.entries.length) {
      renderEmptyItem(el.list, "empty", "No workspaces registered yet.");
      return;
    }
    renderList(el.list, state.entries,
      (entry) => entry.id,
      (entry) => {
        const node = buildRow(entry);
        return { node, update: (next) => updateRow(node, next) };
      });
  }

  // One registry entry as a card: a header row (name + status badge),
  // a labelled identity block (directories, port, optional fields), and
  // a right-aligned action cluster (open, start/stop, edit, delete). On
  // a running instance the whole card is the navigation target (minus
  // the buttons); built once per entry id, later renders call update()
  // to mutate the node in place.
  function buildRow(entry) {
    const node = h("li", { class: "workspace-row", dataset: { id: entry.id } });
    updateRow(node, entry);
    return node;
  }

  // One labelled identity field: a muted label span and the value on
  // its own line, so the record reads as key/value rows instead of
  // glued-together spans.
  function buildField(label, value) {
    return h("div", { class: "workspace-field" },
      h("span", { class: "workspace-field-label", text: label + ": " }),
      h("span", { class: "workspace-field-value", text: value }));
  }

  function updateRow(node, entry) {
    node.textContent = "";
    const status = state.statuses[entry.id] || {};
    const running = status.status === "running";
    // The pointer-cursor affordance for the whole-card navigation
    // target (set here, not at build time: status is not known yet when
    // the row is first built, and updateRow reruns on every refresh).
    node.className = "workspace-row" + (running ? " workspace-row-clickable" : "");
    // The status badge: running shows the pid; stopped/unknown do not.
    const statusText = running && status.pid
      ? "running (pid " + status.pid + ")"
      : String(status.status || WORKSPACE_STATUS_UNKNOWN);
    const badge = h("span", {
      class: "status workspace-status-badge "
        + (running ? "running" : "stopped"),
      text: statusText,
    });
    // The header row: the workspace name left, the status badge right.
    const header = h("div", { class: "workspace-row-header" },
      h("div", { class: "workspace-row-name", text: entry.name }),
      badge);
    // The identity block: one labelled field per line (a muted label
    // span plus the value). Optional fields render only when the entry
    // declares them. A running row's whole card is the primary
    // navigation target (the card-level handler below); a stopped row
    // is inert.
    const meta = h("div", { class: "workspace-row-meta workspace-row-dirs"
      + (running ? " workspace-row-meta-clickable" : "") },
      buildField("Directory", entry.workspace_directory),
      buildField("Data", entry.data_dir),
      buildField("Port", entry.port),
      entry.worktree_root ? buildField("Worktree", entry.worktree_root) : null,
      entry.dist_dir ? buildField("Dist", entry.dist_dir) : null,
      entry.launch_command
        ? buildField("Launch", entry.launch_command) : null);
    // The explicit open button: same navigation as clicking the row.
    // Icon-only buttons carry title + aria-label; the svg is
    // aria-hidden (icons.js rule).
    const open = h("button", {
      type: "button",
      class: "workspace-row-open icon-only",
      hidden: !running,
      html: icon("arrow-top-right-on-square", { size: "sm" }),
      on: { click: () => { openWorkspace(entry, status); } },
    });
    open.setAttribute("title", "Open this workspace's UI");
    open.setAttribute("aria-label", "Open " + entry.name + "'s UI");
    const startBtn = h("button", {
      type: "button",
      class: "icon-only",
      hidden: running,
      html: icon("play", { size: "sm" }),
      on: { click: () => { start(entry); } },
    });
    startBtn.setAttribute("title", "Start this workspace's server");
    startBtn.setAttribute("aria-label", "Start " + entry.name);
    const stopBtn = h("button", {
      type: "button",
      class: "danger icon-only",
      hidden: !running,
      html: icon("stop", { size: "sm" }),
      on: { click: () => { stop(entry); } },
    });
    stopBtn.setAttribute("title", "Stop this workspace's server");
    stopBtn.setAttribute("aria-label", "Stop " + entry.name);
    const editBtn = h("button", {
      type: "button",
      class: "icon-only",
      html: icon("pencil-square", { size: "sm" }),
      on: { click: () => { openEditForm(entry); } },
    });
    editBtn.setAttribute("title", "Edit this workspace's record");
    editBtn.setAttribute("aria-label", "Edit " + entry.name);
    const deleteBtn = h("button", {
      type: "button",
      class: "danger icon-only",
      html: icon("trash", { size: "sm" }),
      on: { click: () => { remove(entry); } },
    });
    deleteBtn.setAttribute("title",
      "Forget this workspace (its data is kept)");
    deleteBtn.setAttribute("aria-label", "Delete " + entry.name);
    // The action cluster: grouped and right-aligned by workspace.css.
    // The dangerous actions (stop, delete) keep the danger class.
    const actions = h("div", { class: "workspace-row-actions" },
      open, startBtn, stopBtn, editBtn, deleteBtn);
    // The whole card is the navigation target on a running row — the
    // user expects to click anywhere on it (header, fields, padding),
    // not just the identity block. Button clicks are excluded: they
    // carry their own actions, and a click on a button bubbles up to
    // this card-level handler, so it would double-fire navigation.
    // A stopped row is inert: there is no UI to navigate into.
    if (running) {
      node.addEventListener("click", (event) => {
        const path = event.composedPath
          ? event.composedPath() : [event.target];
        if (path.some((n) => n && n.tagName === "BUTTON")) return;
        openWorkspace(entry, status);
      });
    }
    node.appendChild(h("div", { class: "workspace-row-content" },
      header, meta, actions));
  }


  // -- data ----------------------------------------------------------------

  // Fetch the registry list plus every entry's instance status; the
  // list and the statuses render together. A failed status fetch keeps
  // the row (status unknown) — the registry list is the source of
  // truth for the row's existence, the status endpoint only enriches.
  async function refresh() {
    let data;
    try {
      data = await api.workspaces();
    } catch (err) {
      setMessage(err.message, true);
      return;
    }
    state.entries = data.workspaces || [];
    const statuses = {};
    if (typeof api.workspaceStatuses === "function") {
      // The control plane serves the aggregated status in one request;
      // a failed fetch falls through to the per-entry path below.
      try {
        const data = await api.workspaceStatuses();
        for (const status of data.statuses || []) {
          if (status && status.workspace_id != null) {
            statuses[status.workspace_id] = status;
          }
        }
      } catch (err) {
        // Fall through: the per-entry fetches below cover it.
      }
    }
    await Promise.all(state.entries
      .filter((entry) => !(entry.id in statuses))
      .map(async (entry) => {
        try {
          const status = await api.request(
            "GET", "/api/workspaces/" + encodeURIComponent(entry.id) + "/status");
          statuses[entry.id] = status;
        } catch (err) {
          // A row with no status still renders; the badge stays neutral.
          statuses[entry.id] = { status: WORKSPACE_STATUS_UNKNOWN };
        }
      }));
    state.statuses = statuses;
    state.loaded = true;
    setMessage("");
    render();
  }

  // -- supervision -----------------------------------------------------------

  async function start(entry) {
    try {
      await api.startWorkspace(entry.id);
    } catch (err) {
      setMessage("Start failed: " + err.message, true);
      return;
    }
    await refresh();
  }

  async function stop(entry) {
    const ok = await confirmFn("Stop " + entry.name +
      "?\nIts server process will shut down.");
    if (!ok) return;
    try {
      await api.stopWorkspace(entry.id);
    } catch (err) {
      setMessage("Stop failed: " + err.message, true);
      return;
    }
    await refresh();
  }

  async function remove(entry) {
    const ok = await confirmFn("Forget this workspace?\n\"" + entry.name +
      "\" will be removed from the registry. Its data is NOT deleted.");
    if (!ok) return;
    try {
      await api.deleteWorkspace(entry.id);
    } catch (err) {
      // The control plane refuses a delete while the instance runs;
      // the refusal message is the actionable guidance (stop first).
      setMessage("Delete failed: " + err.message, true);
      return;
    }
    if (state.form === entry.id) closeForm();
    await refresh();
  }

  // -- add / edit form ---------------------------------------------------------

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
    setMessage(message || "");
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
      setMessage(problem, true);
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
      setMessage(err.message, true);
      return;
    }
    // Capture the mode BEFORE closing: closeForm() resets state.form,
    // so the success line (add mode only) must be decided while the
    // mode is still known.
    const isAdd = state.form === NEW_FORM;
    closeForm();
    await refresh();
    // The confirmation survives the refresh it announces: refresh()
    // ends with setMessage("") on success, so the line is set after
    // the refresh instead of racing it. It goes through domSetMessage
    // directly: unlike setMessage, it must NOT force the form open —
    // the add form was just closed by closeForm().
    if (isAdd) {
      domSetMessage(el.message, "Workspace \"" + payload.name + "\" added.");
    }
  }

  // -- wiring --------------------------------------------------------------------

  // Icons precede their labels (the innerHTML pattern: the markup is a
  // trusted constant and the .icon guard keeps a re-wire from
  // duplicating the icon).
  function wire() {
    if (el.add && !el.add.querySelector(".icon")) {
      el.add.innerHTML = icon("plus") + el.add.innerHTML;
    }
    el.add.addEventListener("click", openAddForm);
    el.form.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      submitForm();
    });
    el.cancel.addEventListener("click", () => { cancelForm(); });
    // The back affordance funnels through the same unsaved-changes
    // confirmation as Cancel.
    if (el.back) {
      el.back.addEventListener("click", () => { cancelForm(); });
    }
    // Escape closes the form only when there are no unsaved changes;
    // with changes pending the user must go through Cancel (which
    // confirms before discarding). Registered on the form so a stray
    // Escape elsewhere on the page never reaches this handler.
    el.form.addEventListener("keydown", onFormKeydown);
    // Modified-marker tracking: every tracked field re-marks itself on
    // input, so the outline and "• modified" suffix follow the user's
    // edits live (edit mode compares against the entry snapshot).
    for (const field of FORM_FIELDS) {
      field.el().addEventListener("input", updateModifiedMarks);
    }
    // Add-mode suggestions fire on both "change" (edit then leave the
    // field) and "blur" (tab out); the pass only fills empty fields.
    el.workspaceDirectory.addEventListener("change",
      applyAddSuggestions);
    el.workspaceDirectory.addEventListener("blur",
      applyAddSuggestions);
  }

  // Navigation helpers (exposed for tests): the URL builder and the
  // row/primary-action navigation.
  function openWorkspace(entry, entryStatus) {
    navigateTo(workspaceServerUrl(entry, entryStatus));
  }

  return { refresh, wire, openAddForm, openEditForm, closeForm,
           cancelForm, start, stop, remove, submitForm, state, el,
           workspaceServerUrl, openWorkspace,
           suggestDataDir, suggestPort };
}

// Registration (registry.js): the switcher loads the registry when
// navigated to, so the statuses are never stale when the user acts on
// them. No polling: status changes only happen through this screen or
// an external kill, and the next visit re-probes.
registerView("workspaces", createWorkspacesModule, {
  viewId: "workspaces-view",
  refresh: (mod) => mod.refresh(),
  onShow: (mod) => mod.refresh(),
});
