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
// list never shifts; openForm/closeForm toggle the two containers. The
// form screen follows the settings screen's idiom: a pinned header
// (title/back affordance + the save/cancel cluster — an icon-only
// cancel beside the save button's text) above a .settings-scroll region
// holding the form and its status line.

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
    addModeSwitch: byId("workspace-add-mode-switch"),
    modeQuick: byId("btn-add-mode-quick"),
    modeFull: byId("btn-add-mode-full"),
    fullControls: byId("workspace-full-controls"),
    identityFull: byId("workspace-identity-full"),
    controls: byId("workspace-form-controls"),
  };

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
  // the NEW sentinel (NEW_FORM in workspaces-form.js) = create.
  const state = {
    entries: [],
    statuses: {},
    form: null,
    loaded: false,
    // The open form's baseline values (see FORM_FIELDS / updateModifiedMarks):
    // null while the form is closed, the entry's values in edit mode,
    // blank fields in add mode.
    formSnapshot: null,
    // The add form's mode ("quick" | "full"), reset to "quick" on
    // every fresh add (workspaces-form.js owns the logic).
    addMode: "quick",
  };

  // The message spans: the list panel's header line and the form
  // screen's status line (inside its scroll region, under the form).
  // Exactly one is ever visible (the two screens swap), and the
  // single-visible-message invariant lives in
  // setMessage: a write lands on the visible span and blanks the
  // hidden sibling, so a message can never bleed across a screen
  // transition. A validation failure answers on three channels: an
  // error toast (toast.js), the offending field's own error state
  // (workspaces-form.js), and this status line. Supervision failures
  // (start/stop/delete) toast alone — they are outcomes, not form
  // validation. A failed refresh toasts + writes this line. Full
  // rules: docs/error-surfacing.md.
  function activeMessageSpan() {
    return el.formView && !el.formView.hidden
      ? el.formMessage : el.message;
  }

  function setMessage(text, isError) {
    const active = activeMessageSpan();
    const inactive = active === el.formMessage ? el.message : el.formMessage;
    domSetMessage(active, text, isError ? "error" : undefined);
    domSetMessage(inactive, "");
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
  // to mutate the node in place. The shared card treatment lives in
  // components.css (.card-row display flip + .interact-card chrome).
  function buildRow(entry) {
    const node = h("li", { class: "interact-card card-row", dataset: { id: entry.id } });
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
    // The shared .card-row class carries cursor: pointer by default;
    // .cursor-default opts a stopped (inert) row back to the default
    // cursor. The marker class is set here, not at build time:
    // status is not known yet when the row is first built, and
    // updateRow reruns on every refresh.
    node.className = "interact-card card-row" + (running ? "" : " cursor-default");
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
      // Failure toast is the primary channel; the status line is the
      // per-surface secondary (see docs/error-surfacing.md).
      toast(err.message, "error");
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
      toast("Start failed: " + err.message, "error");
      return;
    }
    await refresh();
  }

  async function stop(entry) {
    const ok = await confirmFn("Stop " + entry.name +
      "?\nIts server process will shut down.", { confirmLabel: "Stop" });
    if (!ok) return;
    try {
      await api.stopWorkspace(entry.id);
    } catch (err) {
      toast("Stop failed: " + err.message, "error");
      return;
    }
    await refresh();
  }

  async function remove(entry) {
    const ok = await confirmFn("Forget this workspace?\n\"" + entry.name +
      "\" will be removed from the registry. Its data is NOT deleted.",
      { confirmLabel: "Forget" });
    if (!ok) return;
    try {
      await api.deleteWorkspace(entry.id);
    } catch (err) {
      // The control plane refuses a delete while the instance runs;
      // the refusal message is the actionable guidance (stop first).
      toast("Delete failed: " + err.message, "error");
      return;
    }
    if (state.form === entry.id) closeForm();
    await refresh();
  }

  // The add/edit form screen lives in workspaces-form.js (loaded
  // before this file). Constructed with the shared element map and
  // state object (state.form / state.formSnapshot stay in state) and
  // the shell functions the form drives.
  const form = createWorkspacesFormModule({
    el, state, api, confirm: confirmFn,
    callbacks: { setMessage, refresh },
  });
  const { suggestDataDir, suggestPort, applyAddSuggestions, formIsDirty,
          cancelForm, onFormKeydown, openAddForm, openEditForm,
          closeForm, findFormProblem, collectForm, submitForm, isQuickAdd,
          setAddMode, updateAddModeVisibility } = form;

  // -- wiring --------------------------------------------------------------------

  // The header action cluster's icons: save is a check, cancel an
  // X (the danger treatment is the class, the icon carries the
  // affordance). Painted through the innerHTML pattern — the markup is
  // a trusted constant and the .icon guard keeps a re-wire from
  // duplicating the icon — never as an h() child (icons.js rule).
  function paintButtonIcons() {
    // Both header actions are icon-only buttons (the settings screen's
    // cluster idiom); their accessible names come from the title and
    // aria-label the markup sets, so no text label is painted.
    const buttons = [
      [el.save, icon("check")],
      [el.cancel, icon("x-mark")],
      [el.add, icon("plus")],
    ];
    for (const [button, markup] of buttons) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = markup + button.innerHTML;
    }
  }

  // The top-edge fade (css/forms.css) only paints while content is
  // scrolled above the pinned header: toggle data-scrolled on the
  // form's scroll region from its scroll position (settings.js does
  // the same for the settings screen).
  function syncFormScroll() {
    const scroll = el.form.parentNode;
    if (!scroll) return;
    const syncScrolled = () => {
      scroll.dataset.scrolled = scroll.scrollTop > 0 ? "true" : "false";
    };
    scroll.addEventListener("scroll", syncScrolled);
    syncScrolled();
  }

  function wire() {
    paintButtonIcons();
    syncFormScroll();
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
    // Modified-marker tracking lives in the <stylized-field> component
    // itself: it re-evaluates its baseline on the control's own
    // input/change events, so the outline and "• modified" suffix
    // follow the user's edits live (edit mode compares against the
    // entry snapshot).
    // Add-mode suggestions fire on both "change" (edit then leave the
    // field) and "blur" (tab out); the pass only fills empty fields.
    // (Quick-add mode skips the pass entirely — workspaces-form.js.)
    // The listeners sit on the directory field's inner control: the
    // component re-fires those events from the control, and a listener
    // on the host would never see them (shadow-boundary events do not
    // cross to the host's own listeners here).
    el.workspaceDirectory.control.addEventListener("change",
      applyAddSuggestions);
    el.workspaceDirectory.control.addEventListener("blur",
      applyAddSuggestions);
    // The add-mode switch (add mode only): Quick add vs Advanced.
    if (el.modeQuick) {
      el.modeQuick.addEventListener("click", () => { setAddMode("quick"); });
    }
    if (el.modeFull) {
      el.modeFull.addEventListener("click", () => { setAddMode("full"); });
    }
  }

  // Navigation helpers (exposed for tests): the URL builder and the
  // row/primary-action navigation.
  function openWorkspace(entry, entryStatus) {
    navigateTo(workspaceServerUrl(entry, entryStatus));
  }

  return { refresh, wire, openAddForm, openEditForm, closeForm,
           cancelForm, start, stop, remove, submitForm, state, el,
           workspaceServerUrl, openWorkspace,
           suggestDataDir, suggestPort, isQuickAdd, setAddMode,
           updateAddModeVisibility };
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
