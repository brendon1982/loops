"use strict";

// Tests for the control plane's switcher view (static/js/workspaces.js):
// the registry rows (identity fields, live status badge + pid), the
// actions (add / edit / delete / start / stop against mocked API
// responses), the confirm-before-destructive prompts, the surfaced
// delete refusal while an instance runs, and the navigation to a
// running workspace's UI on its port.
//
// The page is the control plane's real shell (control_plane.html with
// the control partials) and it loads the control plane's real script
// set (control_foot.html); the endpoints are the control plane's real
// routes (/api/workspaces CRUD + /start|stop|status). The backend side
// is covered by the Python registry tests.

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { loadClientModules, STATIC_JS, STATIC_DIR,
        assembleControlHtml } = require("./load.js");

const CONTROL_HTML = assembleControlHtml();

// Two registry entries in the /api/workspaces list shape: one with a
// worktree root set, one without.
function workspacesFixture() {
  return { workspaces: [
    {
      id: "w1",
      name: "alpha",
      workspace_directory: "C:\\ws\\alpha",
      data_dir: "C:\\data\\alpha",
      worktree_root: "C:\\ws\\feature-worktrees",
      port: 8001,
      created: 1000,
      updated: 2000,
    },
    {
      id: "w2",
      name: "beta",
      workspace_directory: "C:\\ws\\beta",
      data_dir: "C:\\data\\beta",
      worktree_root: "",
      port: 8002,
      created: 1000,
      updated: 2000,
    },
  ] };
}

// One entry's status in the /api/workspaces/<id>/status shape.
function statusFixture(overrides) {
  return Object.assign({
    workspace_id: "w1",
    name: "alpha",
    status: "running",
    managed: true,
    pid: 4242,
    port: 8001,
    last_error: null,
  }, overrides || {});
}

describe("Workspaces switcher view", () => {
  let dom, ctx, mod, fetchMock, deps;

  // The default fetch mock: the two-entry list, w1 running, w2 stopped.
  // Individual tests may replace specific routes before setup.
  // The control plane's script set, mirrored from control_foot.html.
  // tool-bubble.js rides along: the shared exports block references its
  // ToolBubbleElement unconditionally, and customElements.define is
  // harmless without a <tool-bubble> element in the page.
  const CONTROL_SCRIPTS = ["api.js", "dom.js", "icons.js", "format.js",
    "registry.js", "tool-bubble.js", "confirm.js", "nav.js",
    "workspaces-form.js", "workspaces.js"];

  function setup(options) {
    const opts = options || {};
    dom = buildDom(CONTROL_HTML);
    ctx = loadClientModules(CONTROL_SCRIPTS);
    ctx.document = dom;
    const routes = [
      { method: "GET", url: "/api/workspaces",
        body: opts.list === undefined ? workspacesFixture() : opts.list },
      { method: "GET", url: /\/api\/workspaces\/w1\/status$/,
        body: opts.statusW1 === undefined ? statusFixture() : opts.statusW1 },
      { method: "GET", url: /\/api\/workspaces\/w2\/status$/,
        body: opts.statusW2 === undefined
          ? statusFixture({ workspace_id: "w2", name: "beta", status: "stopped",
                            managed: false, pid: null, port: 8002 })
          : opts.statusW2 },
    ];
    for (const route of (opts.extraRoutes || [])) routes.push(route);
    fetchMock = installFetch(routes);
    // Boot the control plane's real bootstrap (control_main.js): it
    // constructs, wires and initially refreshes every registered view
    // and builds the nav, exactly as the real page does. The module
    // under test is the instance the bootstrap constructed, so the
    // tests drive the same object the real page runs — wiring a
    // second instance would double every handler. Capture the deps
    // the bootstrap hands to the view factories by wrapping the
    // registry entry's factory before control_main runs (same
    // technique as main.test.js). The deps object is shared by every
    // view, so the test confirm fn rides on it; the real
    // <confirm-dialog> element stays untouched (its own behavior is
    // confirm.test.js's job).
    const entry = ctx.getViewRegistry()
      .find((e) => e.name === "workspaces");
    expect(entry).toBeTruthy();
    const realFactory = entry.factory;
    let bootedModule = null;
    entry.factory = function (factoryDeps) {
      deps = factoryDeps;
      deps.confirm = opts.confirm
        || ((text) => { confirmCalls.push(text); return Promise.resolve(true); });
      bootedModule = realFactory(factoryDeps);
      return bootedModule;
    };
    const controlMain = fs.readFileSync(
      path.join(STATIC_JS, "control_main.js"), "utf-8");
    vm.runInContext(controlMain, ctx, { filename: "control_main.js" });
    expect(deps).toBeTruthy();
    expect(bootedModule).toBeTruthy();
    // The module under test is the instance the bootstrap constructed.
    mod = bootedModule;
    // The form's submit handler only fires through a real form-submit
    // event (a button click alone does not dispatch one, even in a
    // browser); wire the test save button to dispatch it, mirroring
    // native form semantics.
    dom.getElementById("btn-workspace-save")
      .addEventListener("click", (event) => {
        if (event.preventDefault) event.preventDefault();
        dom.getElementById("workspace-form")
          .dispatchEvent({ type: "submit", preventDefault() {} });
      });
    return mod;
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  // The rendered <li> rows, skipping the empty placeholder <li>.
  function rows() {
    return [...dom.getElementById("workspaces-list").children]
      .filter((li) => !li.hasClass("empty"));
  }

  function placeholder() {
    return [...dom.getElementById("workspaces-list").children]
      .find((li) => li.hasClass("empty")) || null;
  }

  function button(row, cls) {
    return row.querySelector("." + cls) ||
      [...row.querySelectorAll("button")].find((b) => b.hasClass(cls));
  }

  function message() {
    return dom.getElementById("workspaces-message");
  }

  // The message span of the screen currently visible: the form screen
  // carries its own header message area, so messages set while the
  // form is open surface there instead.
  function visibleMessage() {
    const formView = dom.getElementById("workspace-form-view");
    return formView && !formView.hidden
      ? dom.getElementById("workspace-form-message") : message();
  }

  // The list screen container: hidden while the form screen is up.
  function listScreen() {
    return dom.getElementById("workspaces-list-screen");
  }

  function formView() {
    return dom.getElementById("workspace-form-view");
  }

  // The confirm dialogue's answer, recorded by the deps' confirm fn.
  // setup() wires opts.confirm into the deps it captures; a test that
  // declares confirmStub passes its fn as opts.confirm.
  let confirmCalls = [];
  function confirmStub(answer) {
    const calls = [];
    return {
      calls,
      fn: (text) => { calls.push(text); return Promise.resolve(answer); },
    };
  }

  // -- nav / registration ---------------------------------------------------

  // UI scoping contract (docs/multi-workspace-plan/03-future-phases.md,
  // Phase 8): the control plane page registers ONLY the switcher view
  // and loads no board/chat/events/health/settings modules — the
  // workspace servers serve those surfaces; the control plane serves
  // none of their endpoints.
  it("the control plane page registers only the switcher view", () => {
    setup();
    const names = ctx.getViewRegistry().map((e) => e.name);
    expect(Array.from(names)).toEqual(["workspaces"]);
  });

  it("the control plane page loads none of the workspace-server view modules", () => {
    const html = CONTROL_HTML;
    for (const mod of ["board.js", "chat.js", "events-view.js",
                       "health-view.js", "runs.js", "settings.js",
                       "main.js"]) {
      expect(html).not.toContain("js/" + mod);
    }
    // No instance indicator either: identity belongs to the workspace
    // servers' pages, not the control plane shell.
    expect(html).not.toContain("instance-indicator.js");
    expect(html).not.toContain("id=\"instance-indicator\"");
  });

  it("the side menu has the Workspaces button as the switcher view", () => {
    setup();
    const views = dom.querySelectorAll("nav.side-nav button")
      .map((b) => b.dataset.view);
    expect(views).toEqual(["workspaces"]);
  });

  it("the view registry includes the workspaces view with its container id", () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "workspaces");
    expect(entry).toBeTruthy();
    expect(entry.meta.viewId).toBe("workspaces-view");
    expect(typeof entry.meta.refresh).toBe("function");
    expect(typeof entry.meta.onShow).toBe("function");
  });

  it("the switcher view is shown on boot (the only view the page serves)", () => {
    setup();
    expect(dom.getElementById("workspaces-view").hidden).toBeFalsy();
    const active = dom.querySelectorAll("nav.side-nav button")
      .find((b) => b.hasClass("active"));
    expect(active.dataset.view).toBe("workspaces");
  });

  // -- rendering -----------------------------------------------------------

  it("renders one row per registry entry with its identity fields", async () => {
    setup();
    await mod.refresh();
    await flush();
    const list = rows();
    expect(list).toHaveLength(2);
    const alpha = list.find((li) => li.dataset.id === "w1");
    expect(alpha).toBeTruthy();
    const text = alpha.textContent;
    expect(text).toContain("alpha");
    expect(text).toContain("C:\\ws\\alpha");
    expect(text).toContain("C:\\data\\alpha");
    expect(text).toContain("8001");
    expect(text).toContain("C:\\ws\\feature-worktrees");
    const beta = list.find((li) => li.dataset.id === "w2");
    // An unset worktree root renders no worktree line at all.
    expect(beta.textContent).not.toContain("Worktree:");
  });

  it("renders dist and launch lines only when the entry declares them", async () => {
    // w1 declares a dist location and a launch command; w2 declares
    // neither (its fixture entry predates the fields — undefined must
    // render no line, not "undefined").
    const list = workspacesFixture();
    list.workspaces[0].dist_dir = "C:\\dist\\alpha";
    list.workspaces[0].launch_command = "python server.py --port 8001";
    setup({ list });
    await mod.refresh();
    await flush();
    const rowsById = Object.fromEntries(
      rows().map((li) => [li.dataset.id, li]));
    expect(rowsById.w1.textContent).toContain("Dist: C:\\dist\\alpha");
    expect(rowsById.w1.textContent)
      .toContain("Launch: python server.py --port 8001");
    expect(rowsById.w2.textContent).not.toContain("Dist:");
    expect(rowsById.w2.textContent).not.toContain("Launch:");
    expect(rowsById.w2.textContent).not.toContain("undefined");
  });

  it("shows the live status badge with the pid on running rows", async () => {
    setup();
    await mod.refresh();
    await flush();
    const list = rows();
    const alphaBadge = list.find((li) => li.dataset.id === "w1")
      .querySelector(".workspace-status-badge");
    expect(alphaBadge.hasClass("running")).toBeTruthy();
    expect(alphaBadge.textContent).toBe("running (pid 4242)");
    const betaBadge = list.find((li) => li.dataset.id === "w2")
      .querySelector(".workspace-status-badge");
    expect(betaBadge.hasClass("stopped")).toBeTruthy();
    expect(betaBadge.textContent).toBe("stopped");
  });

  it("renders a neutral status when the status fetch fails", async () => {
    // The mock returns the FIRST matching route, so a failure route
    // appended after the default success route would be shadowed:
    // rebuild the mock with the failure route first.
    setup();
    fetchMock.restore();
    fetchMock = installFetch([
      { method: "GET", url: "/api/workspaces", body: workspacesFixture() },
      { method: "GET", url: /\/api\/workspaces\/w1\/status$/,
        status: 500, body: { error: "boom" } },
      { method: "GET", url: /\/api\/workspaces\/w2\/status$/,
        body: statusFixture({ workspace_id: "w2", name: "beta",
          status: "stopped", managed: false, pid: null, port: 8002 }) },
    ]);
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const badge = alpha.querySelector(".workspace-status-badge");
    expect(badge.hasClass("running")).toBeFalsy();
    expect(badge.textContent).toBe("unknown");
  });

  it("renders an empty-state placeholder for an empty registry", async () => {
    setup({ list: { workspaces: [] } });
    await mod.refresh();
    await flush();
    expect(rows()).toHaveLength(0);
    expect(placeholder()).toBeTruthy();
    expect(placeholder().textContent).toContain("No workspaces");
  });

  it("surfaces a failed list fetch as the error message", async () => {
    setup({ extraRoutes: [{ method: "GET", url: "/api/workspaces",
      status: 500, body: { error: "registry down" } }] });
    // The route order matters: the later-registered failure route would
    // be shadowed by the list route above, so register a failing one
    // by replacing the whole mock instead.
    fetchMock.restore();
    fetchMock = installFetch([
      { method: "GET", url: "/api/workspaces", status: 500,
        body: { error: "registry down" } },
    ]);
    // Let the boot refreshes (nav onShow + meta refresh) settle first:
    // they end with setMessage("") and would otherwise clear the error
    // message this test sets, racing with it.
    await flush();
    await mod.refresh();
    await flush();
    expect(message().textContent).toContain("registry down");
    expect(message().hasClass("error")).toBeTruthy();
  });

  // -- navigation to the workspace UI --------------------------------------

  it("shows the open button on running rows only", async () => {
    setup();
    await mod.refresh();
    await flush();
    const list = rows();
    const alpha = list.find((li) => li.dataset.id === "w1");
    const beta = list.find((li) => li.dataset.id === "w2");
    const openAlpha = button(alpha, "workspace-row-open");
    const openBeta = button(beta, "workspace-row-open");
    // The open action is a same-tab navigation (window.location.assign),
    // not a new tab: the user lands IN the workspace's UI.
    expect(openAlpha.tagName).toBe("BUTTON");
    expect(openAlpha.hidden).toBeFalsy();
    // A stopped row hides the open button: there is no UI to get into.
    expect(openBeta.hidden).toBeTruthy();
  });

  it("the open button navigates to the workspace's UI on its port", async () => {
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    button(alpha, "workspace-row-open").click();
    // The fake location has no hostname; the module falls back to the
    // loopback host. The status payload's port wins over the entry's.
    expect(ctx.window.location.assigned)
      .toEqual(["http://127.0.0.1:8001"]);
  });

  it("the open button carries aria-label and title (icon-only convention)", async () => {
    setup();
    await mod.refresh();
    await flush();
    const open = button(rows()[0], "workspace-row-open");
    expect(open.attributes["aria-label"]).toContain("Open");
    expect(open.attributes.title).toBeTruthy();
  });

  // -- start / stop --------------------------------------------------------

  it("start posts to the start endpoint and refreshes", async () => {
    // After the start the module re-fetches the status list; the mock's
    // status route must report w2 as running for the badge assertion
    // (first-match-wins, so no shadowing extraRoutes here).
    setup({ statusW2: statusFixture({ workspace_id: "w2", name: "beta",
      status: "running", managed: true, pid: 99, port: 8002 }),
      extraRoutes: [
        { method: "POST", url: /\/api\/workspaces\/w2\/start$/,
          body: statusFixture({ workspace_id: "w2", name: "beta",
            status: "running", pid: 99, port: 8002 }) },
      ] });
    await mod.refresh();
    await flush();
    const beta = rows().find((li) => li.dataset.id === "w2");
    button(beta, "icon-only"); // sanity: row rendered
    const startBtn = [...beta.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Start"));
    startBtn.click();
    await flush(); await flush();
    const starts = fetchMock.calls.filter((c) => c.url.endsWith("/w2/start"));
    expect(starts).toHaveLength(1);
    // After the refresh the row shows the new running status.
    const badge = rows().find((li) => li.dataset.id === "w2")
      .querySelector(".workspace-status-badge");
    expect(badge.hasClass("running")).toBeTruthy();
  });

  it("start surfaces the failure message from the server", async () => {
    setup({ extraRoutes: [{ method: "POST", url: /\/api\/workspaces\/w2\/start$/,
      status: 409, body: { error: "Instance already running (pid 99)." } }] });
    await mod.refresh();
    await flush();
    const beta = rows().find((li) => li.dataset.id === "w2");
    const startBtn = [...beta.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Start"));
    startBtn.click();
    await flush(); await flush();
    expect(message().textContent).toContain("already running");
  });

  it("stop confirms before acting and posts to the stop endpoint", async () => {
    const confirm = confirmStub(true);
    // The post-action refresh re-fetches statuses; report w1 stopped so
    // the badge assertion reflects the refreshed state.
    setup({ confirm: confirm.fn, statusW1: statusFixture({ status: "stopped",
      managed: false, pid: null }), extraRoutes: [
      { method: "POST", url: /\/api\/workspaces\/w1\/stop$/,
        body: statusFixture({ status: "stopped", pid: null }) },
    ] });
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const stopBtn = [...alpha.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Stop"));
    stopBtn.click();
    await flush(); await flush(); await flush();
    expect(confirm.calls).toHaveLength(1);
    expect(confirm.calls[0]).toContain("alpha");
    const stops = fetchMock.calls.filter((c) => c.url.endsWith("/w1/stop"));
    expect(stops).toHaveLength(1);
    const badge = rows().find((li) => li.dataset.id === "w1")
      .querySelector(".workspace-status-badge");
    expect(badge.hasClass("stopped")).toBeTruthy();
  });

  it("stop cancels without posting when the confirmation is declined", async () => {
    const confirm = confirmStub(false);
    setup({ confirm: confirm.fn });
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const stopBtn = [...alpha.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Stop"));
    stopBtn.click();
    await flush(); await flush();
    expect(confirm.calls).toHaveLength(1);
    expect(fetchMock.calls.filter((c) => c.url.endsWith("/w1/stop")))
      .toHaveLength(0);
  });

  // -- delete ---------------------------------------------------------------

  it("delete confirms, posts DELETE, and drops the row", async () => {
    const confirm = confirmStub(true);
    // One mock for the whole test: the list route is a function of the
    // call sequence — the initial refresh sees both entries, the
    // post-delete refresh sees only w1 (first-match-wins makes the
    // ordering matter, so no extraRoutes here).
    let listCalls = 0;
    setup({ confirm: confirm.fn });
    fetchMock.restore();
    fetchMock = installFetch([
      { method: "GET", url: "/api/workspaces",
        body: () => {
          listCalls += 1;
          return listCalls === 1
            ? workspacesFixture()
            : { workspaces: [workspacesFixture().workspaces[0]] };
        } },
      { method: "GET", url: /w1\/status$/, body: statusFixture() },
      { method: "GET", url: /w2\/status$/,
        body: statusFixture({ workspace_id: "w2", name: "beta",
          status: "stopped", managed: false, pid: null, port: 8002 }) },
      { method: "DELETE", url: /\/api\/workspaces\/w2$/, body: { ok: true } },
    ]);
    await mod.refresh();
    await flush();
    expect(rows()).toHaveLength(2);
    const beta = rows().find((li) => li.dataset.id === "w2");
    const deleteBtn = [...beta.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Forget"));
    deleteBtn.click();
    await flush(); await flush(); await flush();
    expect(confirm.calls).toHaveLength(1);
    expect(confirm.calls[0]).toContain("beta");
    expect(fetchMock.calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
    // After the refresh (list now has one entry) the beta row is gone.
    expect(rows().map((li) => li.dataset.id)).toEqual(["w1"]);
  });

  it("surfaces the control plane's delete refusal while the instance runs", async () => {
    setup({ extraRoutes: [{ method: "DELETE", url: /\/api\/workspaces\/w1$/,
      status: 409, body: { error: "Cannot delete workspace 'alpha' while its instance is running (pid held by the launch manager). Stop it first." } }] });
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const deleteBtn = [...alpha.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Forget"));
    deleteBtn.click();
    await flush(); await flush(); await flush();
    expect(message().textContent).toContain("Stop it first");
    expect(message().hasClass("error")).toBeTruthy();
    // The row survives the refused delete.
    expect(rows().map((li) => li.dataset.id)).toEqual(["w1", "w2"]);
  });

  it("delete cancels without posting when the confirmation is declined", async () => {
    setup({ confirm: (() => Promise.resolve(false)) });
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const deleteBtn = [...alpha.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Forget"));
    deleteBtn.click();
    await flush(); await flush();
    expect(fetchMock.calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
  });

  // -- add / edit form ------------------------------------------------------

  it("the Add button opens a blank form; submit posts the create payload", async () => {
    setup({ extraRoutes: [
      { method: "POST", url: "/api/workspaces", status: 201,
        body: Object.assign({}, workspacesFixture().workspaces[0],
          { id: "w3", name: "gamma", port: 8003 }) },
    ] });
    dom.getElementById("btn-add-workspace").click();
    const form = dom.getElementById("workspace-form");
    expect(form.hidden).toBeFalsy();
    // The form is its own screen: it replaces the list screen while
    // open, so the list neither shifts nor reflows underneath it.
    expect(formView().hidden).toBeFalsy();
    expect(listScreen().hidden).toBeTruthy();
    expect(dom.getElementById("workspace-form-title").textContent)
      .toBe("Add workspace");
    expect(dom.getElementById("workspace-name").value).toBe("");
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("workspace-data-dir").value = "C:\\data\\gamma";
    dom.getElementById("workspace-port").value = "8003";
    dom.getElementById("workspace-dist-dir").value = "C:\\dist\\gamma";
    dom.getElementById("workspace-launch-command")
      .value = "python server.py --port 8003";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    const creates = fetchMock.calls
      .filter((c) => c.method === "POST" && c.url === "/api/workspaces");
    expect(creates).toHaveLength(1);
    const sent = JSON.parse(creates[0].options.body);
    expect(sent.name).toBe("gamma");
    expect(sent.workspace_directory).toBe("C:\\ws\\gamma");
    expect(sent.data_dir).toBe("C:\\data\\gamma");
    expect(sent.port).toBe(8003);
    // A create with no worktree root omits the field entirely.
    expect("worktree_root" in sent).toBe(false);
    // Declared optionals are carried through on create.
    expect(sent.dist_dir).toBe("C:\\dist\\gamma");
    expect(sent.launch_command).toBe("python server.py --port 8003");
    // The form closes after a successful submit and the list screen
    // is back; the success confirmation shows on the list screen.
    expect(form.hidden).toBeTruthy();
    expect(formView().hidden).toBeTruthy();
    expect(listScreen().hidden).toBeFalsy();
    // A success confirmation names the new workspace in the message
    // area, without the error styling.
    expect(message().textContent).toContain("gamma");
    expect(message().hasClass("error")).toBeFalsy();
  });

  it("add mode shows the form title and a one-line hint per field", async () => {
    setup();
    await flush();
    mod.openAddForm();
    // Every field carries a one-line hint under it (the settings-form
    // hint pattern), so the guided add form explains each field.
    const hintFor = {
      "workspace-name": "A friendly label",
      "workspace-directory": "source-code directory",
      "workspace-data-dir": "board, chats, settings, logs",
      "workspace-worktree-root": "feature worktrees",
      "workspace-dist-dir": "re-distributed build",
      "workspace-launch-command": "built-in default",
      "workspace-port": "unique across workspaces",
    };
    for (const [inputId, phrase] of Object.entries(hintFor)) {
      const input = dom.getElementById(inputId);
      expect(input).toBeTruthy();
      // The hint is the <small class="hint"> among the siblings AFTER
      // the input in the settings-section grid (walking all siblings
      // would pick the PREVIOUS field's hint).
      let hint = null;
      const sibs = [...input.parentNode.children];
      for (const sib of sibs.slice(sibs.indexOf(input) + 1)) {
        if (hint) break;
        if (sib.hasClass("hint")) hint = sib;
      }
      expect(hint).toBeTruthy();
      expect(hint.textContent).toContain(phrase);
    }
  });

  it("every field carries a concrete example line in the hint-example class", async () => {
    setup();
    await flush();
    mod.openAddForm();
    // Each field hint is followed by a <small class="hint-example">
    // carrying a concrete, realistic value (Windows-style paths
    // consistent with the rest of the system), so users see what a
    // good value looks like, not just what the field means.
    const exampleFor = {
      "workspace-name": "Research Bot",
      "workspace-directory": "C:\\systems\\research",
      "workspace-data-dir": "C:\\systems\\research-data",
      "workspace-worktree-root": "C:\\systems\\research-worktrees",
      "workspace-dist-dir": "C:\\systems\\research-dist",
      "workspace-port": "8001",
      "workspace-launch-command":
        "python server.py --data-dir C:\\systems\\research-data",
    };
    for (const [inputId, example] of Object.entries(exampleFor)) {
      const input = dom.getElementById(inputId);
      expect(input).toBeTruthy();
      // The example is the <small class="hint-example"> immediately
      // after the field's prose hint in the settings-section grid.
      let hint = null;
      const sibs = [...input.parentNode.children];
      for (const sib of sibs.slice(sibs.indexOf(input) + 1)) {
        if (hint) break;
        if (sib.hasClass("hint")) hint = sib;
      }
      expect(hint).toBeTruthy();
      // .children filters the whitespace text nodes the harness DOM
      // emits, so the next element sibling is the example line.
      const hintSibs = [...hint.parentNode.children];
      const next = hintSibs[hintSibs.indexOf(hint) + 1];
      expect(next).toBeTruthy();
      expect(next.hasClass("hint-example")).toBe(true);
      expect(next.hasClass("hint")).toBe(false);
      expect(next.textContent).toContain(example);
    }
  });

  it("example lines are styled distinctly from the prose hints by workspace.css", () => {
    // The JS harness does not load CSS; assert the stylesheet gives
    // .hint-example a distinct treatment (muted monospace) so
    // examples read as examples, not instructions, and that the
    // modified-marker suffix still targets only the prose .hint.
    const css = fs.readFileSync(
      path.join(STATIC_DIR, "css", "workspace.css"), "utf-8");
    const exampleBlock = css.match(/\.workspace-form \.hint-example\s*\{[^}]*\}/);
    expect(exampleBlock).toBeTruthy();
    expect(exampleBlock[0]).toContain("monospace");
    expect(exampleBlock[0]).toContain("var(--muted)");
    // The modified suffix rule targets .hint, not .hint-example, so
    // the two lines coexist on a modified field.
    expect(css).toContain(".workspace-form .modified + .hint::after");
  });

  it("edit mode marks a field as modified while its example line stays in place", async () => {
    setup();
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    const name = dom.getElementById("workspace-name");
    // Walk the grid's element children (.children skips the
    // whitespace text nodes the harness DOM emits): prose hint
    // first, then the example line.
    const nameSibs = [...name.parentNode.children];
    const hint = nameSibs[nameSibs.indexOf(name) + 1];
    expect(hint.hasClass("hint")).toBe(true);
    const example = nameSibs[nameSibs.indexOf(hint) + 1];
    expect(example.hasClass("hint-example")).toBe(true);
    // Marking the input with the modified class (a value differing
    // from the entry's "alpha") does not touch the example line: it
    // keeps its class and text.
    name.value = "gamma";
    name.dispatchEvent({ type: "input" });
    expect(name.hasClass("modified")).toBe(true);
    expect(example.hasClass("hint-example")).toBe(true);
    expect(example.hasClass("modified")).toBe(false);
  });

  it("add mode suggests a data dir and free port for empty fields", async () => {
    setup();
    // Let the boot refresh populate state.entries (ports 8001/8002).
    await mod.refresh();
    await flush();
    mod.openAddForm();
    const dirField = dom.getElementById("workspace-directory");
    const dataField = dom.getElementById("workspace-data-dir");
    const portField = dom.getElementById("workspace-port");
    dirField.value = "C:\\ws\\gamma";
    // The suggestion pass runs on both blur and change; the harness's
    // blur() does not fire listeners, so dispatch the event directly.
    dirField.dispatchEvent({ type: "blur" });
    expect(dataField.value).toBe("C:\\ws\\gamma\\data");
    expect(portField.value).toBe("8000");
    // The registry's ports (8001, 8002) count as taken.
    expect(mod.suggestPort()).toBe("8000");
    dirField.value = "C:\\ws\\delta";
    portField.value = "";
    dirField.dispatchEvent({ type: "change" });
    expect(portField.value).toBe("8000");
    expect(dataField.value).toBe("C:\\ws\\gamma\\data");
  });

  it("suggestions never overwrite typed input", async () => {
    setup();
    await mod.refresh();
    await flush();
    mod.openAddForm();
    const dirField = dom.getElementById("workspace-directory");
    dirField.value = "C:\\ws\\gamma";
    // The user typed their own data dir and port BEFORE leaving the
    // directory field: both must survive the suggestion pass untouched.
    dom.getElementById("workspace-data-dir").value = "D:\\my-data";
    dom.getElementById("workspace-port").value = "9100";
    dirField.dispatchEvent({ type: "blur" });
    expect(dom.getElementById("workspace-data-dir").value).toBe("D:\\my-data");
    expect(dom.getElementById("workspace-port").value).toBe("9100");
    // Edit mode gets no suggestions at all.
    const fixture = workspacesFixture();
    mod.openEditForm(fixture.workspaces[1]);
    dom.getElementById("workspace-directory").value = "C:\\other";
    dom.getElementById("workspace-data-dir").value = "";
    dirField.dispatchEvent({ type: "blur" });
    expect(dom.getElementById("workspace-data-dir").value).toBe("");
  });

  it("the form validates required fields and absolute paths client-side", async () => {
    setup();
    // Let the boot refreshes settle: they end with setMessage("") and
    // would otherwise race with the validation messages below.
    await flush();
    mod.openAddForm();
    dom.getElementById("btn-workspace-save").click();
    await flush();
    expect(visibleMessage().textContent).toContain("Name");
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "relative/dir";
    dom.getElementById("btn-workspace-save").click();
    await flush();
    expect(visibleMessage().textContent).toContain("absolute path");
    expect(fetchMock.calls
      .filter((c) => c.method === "POST" && c.url === "/api/workspaces"))
      .toHaveLength(0);
  });

  it("Cancel closes the form without posting", async () => {
    setup();
    mod.openAddForm();
    dom.getElementById("btn-workspace-cancel").click();
    expect(dom.getElementById("workspace-form").hidden).toBeTruthy();
    expect(fetchMock.calls.filter((c) => c.method === "POST")).toHaveLength(0);
  });

  it("opening the form hides the list screen and closing it restores the list", async () => {
    setup();
    await mod.refresh();
    await flush();
    // The list screen is the only screen on boot.
    expect(listScreen().hidden).toBeFalsy();
    expect(formView().hidden).toBeTruthy();
    mod.openAddForm();
    // Opening the form swaps the screens: the list is not merely
    // pushed down — it is hidden while the form screen is up.
    expect(formView().hidden).toBeFalsy();
    expect(listScreen().hidden).toBeTruthy();
    mod.closeForm();
    expect(formView().hidden).toBeTruthy();
    expect(listScreen().hidden).toBeFalsy();
  });

  it("the title is the back affordance and the header places it right", async () => {
    // The screen title doubles as the back affordance: a button
    // wrapping the h2 (not a separate Back button), and the header
    // carries the class that right-aligns it.
    setup();
    mod.openAddForm();
    const back = dom.getElementById("btn-workspace-back");
    expect(back).toBeTruthy();
    // The harness's element querySelectorAll does not support tag
    // selectors; check the child directly instead.
    expect(back.children.length).toBe(1);
    expect(back.children[0].tagName).toBe("H2");
    // The harness DOM has no closest(): walk the parents by hand.
    const header = back;
    let node = back;
    while (node && !(node.hasClass && node.hasClass("panel-header"))) {
      node = node.parentNode;
    }
    expect(node).toBeTruthy();
    expect(node.hasClass("workspace-form-header")).toBeTruthy();
    // No standalone "Back" text button remains: the header's only
    // button is the title-as-back-affordance itself.
    expect(node.querySelectorAll("button")).toHaveLength(1);
    expect(node.querySelectorAll("button")[0]).toBe(back);
  });

  it("Cancel carries the danger treatment", () => {
    // Cancel discards the form's edits, so it reads as destructive.
    setup();
    const cancel = dom.getElementById("btn-workspace-cancel");
    expect(cancel.classList.contains("danger")).toBeTruthy();
  });

  it("the back affordance closes the form view through cancelForm", async () => {
    const confirm = confirmStub(true);
    setup({ confirm: confirm.fn });
    await mod.refresh();
    await flush();
    // Clean form: no confirmation, straight back to the list screen.
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("btn-workspace-back").click();
    await flush(); await flush();
    expect(confirm.calls).toHaveLength(0);
    expect(formView().hidden).toBeTruthy();
    expect(listScreen().hidden).toBeFalsy();
    // Dirty form: the back affordance funnels through the same
    // unsaved-changes confirmation as Cancel.
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("workspace-port").value = "9001";
    dom.getElementById("btn-workspace-back").click();
    await flush(); await flush();
    expect(confirm.calls).toHaveLength(1);
    expect(confirm.calls[0].toLowerCase()).toContain("unsaved");
    expect(formView().hidden).toBeTruthy();
    expect(listScreen().hidden).toBeFalsy();
    // A declined discard keeps the form screen up.
    const declined = confirmStub(false);
    setup({ confirm: declined.fn });
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("workspace-port").value = "9001";
    dom.getElementById("btn-workspace-back").click();
    await flush(); await flush();
    expect(formView().hidden).toBeFalsy();
    expect(listScreen().hidden).toBeTruthy();
  });

  it("validation messages surface on the form screen while it is open", async () => {
    setup();
    await flush();
    mod.openAddForm();
    dom.getElementById("btn-workspace-save").click();
    await flush();
    // The message lands in the form screen's own header area, not in
    // the hidden list panel's span.
    expect(visibleMessage().textContent).toContain("Name");
    expect(visibleMessage()).toBe(
      dom.getElementById("workspace-form-message"));
    expect(message().textContent).toBe("");
  });

  it("edit pre-fills the form and submits a partial update payload", async () => {
    setup({ extraRoutes: [
      { method: "PUT", url: /\/api\/workspaces\/w1$/,
        body: Object.assign({}, workspacesFixture().workspaces[0],
          { port: 9001 }) },
    ] });
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const editBtn = [...alpha.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Edit"));
    editBtn.click();
    const form = dom.getElementById("workspace-form");
    expect(form.hidden).toBeFalsy();
    // The title names the workspace being edited, not a generic label.
    expect(dom.getElementById("workspace-form-title").textContent)
      .toBe("Edit alpha");
    expect(dom.getElementById("workspace-name").value).toBe("alpha");
    expect(dom.getElementById("workspace-directory").value)
      .toBe("C:\\ws\\alpha");
    expect(dom.getElementById("workspace-worktree-root").value)
      .toBe("C:\\ws\\feature-worktrees");
    dom.getElementById("workspace-port").value = "9001";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    const puts = fetchMock.calls
      .filter((c) => c.method === "PUT");
    expect(puts).toHaveLength(1);
    const sent = JSON.parse(puts[0].options.body);
    expect(sent.port).toBe(9001);
    expect(form.hidden).toBeTruthy();
  });

  it("edit of an entry without a worktree root submits an empty-string disable", async () => {
    setup({ extraRoutes: [
      { method: "PUT", url: /\/api\/workspaces\/w2$/,
        body: workspacesFixture().workspaces[1] },
    ] });
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[1]);
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    const puts = fetchMock.calls.filter((c) => c.method === "PUT");
    expect(puts).toHaveLength(1);
    const sent = JSON.parse(puts[0].options.body);
    expect(sent.worktree_root).toBe("");
  });

  it("the form's optional dist/launch fields are blank on a fresh create", async () => {
    setup();
    mod.openAddForm();
    expect(dom.getElementById("workspace-dist-dir").value).toBe("");
    expect(dom.getElementById("workspace-launch-command").value).toBe("");
  });

  it("a create with unset optionals omits dist_dir and launch_command", async () => {
    setup({ extraRoutes: [
      { method: "POST", url: "/api/workspaces", status: 201,
        body: Object.assign({}, workspacesFixture().workspaces[0],
          { id: "w3", name: "gamma", port: 8003 }) },
    ] });
    dom.getElementById("btn-add-workspace").click();
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("workspace-data-dir").value = "C:\\data\\gamma";
    dom.getElementById("workspace-port").value = "8003";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    const creates = fetchMock.calls
      .filter((c) => c.method === "POST" && c.url === "/api/workspaces");
    expect(creates).toHaveLength(1);
    const sent = JSON.parse(creates[0].options.body);
    expect("dist_dir" in sent).toBe(false);
    expect("launch_command" in sent).toBe(false);
  });

  it("edit pre-fills and submits dist_dir and launch_command, clearing on empty", async () => {
    const fixture = workspacesFixture();
    fixture.workspaces[1].dist_dir = "C:\\dist\\beta";
    fixture.workspaces[1].launch_command = "python server.py";
    setup({ extraRoutes: [
      { method: "PUT", url: /\/api\/workspaces\/w2$/,
        body: fixture.workspaces[1] },
    ] });
    await mod.refresh();
    await flush();
    mod.openEditForm(fixture.workspaces[1]);
    expect(dom.getElementById("workspace-dist-dir").value)
      .toBe("C:\\dist\\beta");
    expect(dom.getElementById("workspace-launch-command").value)
      .toBe("python server.py");
    // Clearing both fields disables them on update ("" is the store's
    // clear rule, not an omission).
    dom.getElementById("workspace-dist-dir").value = "";
    dom.getElementById("workspace-launch-command").value = "";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    const puts = fetchMock.calls.filter((c) => c.method === "PUT");
    expect(puts).toHaveLength(1);
    const sent = JSON.parse(puts[0].options.body);
    expect(sent.dist_dir).toBe("");
    expect(sent.launch_command).toBe("");
  });

  it("the form validates the optional fields' shape client-side", async () => {
    setup();
    // Let the boot refreshes settle: they end with setMessage("") and
    // would otherwise race with the validation messages below.
    await flush();
    mod.openAddForm();
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("workspace-data-dir").value = "C:\\data\\gamma";
    dom.getElementById("workspace-port").value = "8003";
    dom.getElementById("workspace-dist-dir").value = "relative/dist";
    dom.getElementById("btn-workspace-save").click();
    await flush();
    expect(visibleMessage().textContent).toContain("Dist directory");
    expect(visibleMessage().textContent).toContain("absolute path");
    dom.getElementById("workspace-dist-dir").value = "C:\\dist\\gamma";
    dom.getElementById("workspace-launch-command")
      .value = 'python "server.py"';
    dom.getElementById("btn-workspace-save").click();
    await flush();
    expect(visibleMessage().textContent).toContain("double-quote");
    expect(fetchMock.calls
      .filter((c) => c.method === "POST" && c.url === "/api/workspaces"))
      .toHaveLength(0);
  });

  it("a running row's card click navigates to its UI", async () => {
    // w1 is the running entry in the default fixture. The whole card is
    // the navigation target, so a click on the row itself (any region:
    // header, fields, padding) navigates.
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    alpha.dispatchEvent({ type: "click", target: alpha });
    expect(ctx.window.location.assigned)
      .toEqual(["http://127.0.0.1:8001"]);
  });

  it("a running row's header click navigates to its UI", async () => {
    // The name/badge header is part of the card's navigation target.
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const header = alpha.querySelector(".workspace-row-header");
    header.dispatchEvent({ type: "click", target: header });
    expect(ctx.window.location.assigned)
      .toEqual(["http://127.0.0.1:8001"]);
  });

  it("a button click on a running row does not double-navigate", async () => {
    // Buttons carry their own actions; a click on one bubbles up to
    // the card-level navigation handler, which must not fire on top of
    // it. The edit button's click goes through the edit form instead.
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const edit = [...alpha.querySelectorAll("button")]
      .find((b) => (b.attributes.title || "").startsWith("Edit"));
    edit.click();
    expect(ctx.window.location.assigned).toEqual([]);
    // The edit form opened instead of navigating.
    expect(formView().hidden).toBeFalsy();
    expect(dom.getElementById("workspace-form-title").textContent)
      .toBe("Edit alpha");
  });

  it("a stopped row's card is inert", async () => {
    setup();
    await mod.refresh();
    await flush();
    const beta = rows().find((li) => li.dataset.id === "w2");
    // w2 is stopped: there is no UI to navigate into, so a click on
    // the card does nothing.
    beta.dispatchEvent({ type: "click", target: beta });
    expect(ctx.window.location.assigned).toEqual([]);
  });

  it("a failed create surfaces the server's validation message", async () => {
    setup({ extraRoutes: [
      { method: "POST", url: "/api/workspaces", status: 409,
        body: { error: "A workspace named 'gamma' already exists." } },
    ] });
    // Let the boot refreshes settle: they end with setMessage("") and
    // would otherwise race with the error message this test checks.
    await flush();
    mod.openAddForm();
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("workspace-data-dir").value = "C:\\data\\gamma";
    dom.getElementById("workspace-port").value = "8003";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush();
    expect(visibleMessage().textContent).toContain("already exists");
    // The form stays open so the user can correct the entry.
    expect(dom.getElementById("workspace-form").hidden).toBeFalsy();
  });

  // -- card layout structure --------------------------------------------------

  it("each row is a card: a header row with the name left and the badge right", async () => {
    setup();
    await mod.refresh();
    await flush();
    for (const row of rows()) {
      const header = row.querySelector(".workspace-row-header");
      expect(header).toBeTruthy();
      // The name and the status badge are both in the header row, and
      // nothing else is.
      const name = header.querySelector(".workspace-row-name");
      expect(name).toBeTruthy();
      expect(name.textContent).not.toBe("");
      const badge = header.querySelector(".workspace-status-badge");
      expect(badge).toBeTruthy();
      expect(header.children).toHaveLength(2);
      // The badge lives in the header, not the action cluster.
      expect(row.querySelector(".workspace-row-actions")
        .querySelector(".workspace-status-badge")).toBeNull();
    }
  });

  it("the identity block renders labelled field rows for directory, data and port", async () => {
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const meta = alpha.querySelector(".workspace-row-meta");
    const fields = meta.querySelectorAll(".workspace-field")
      .map((f) => ({
        label: f.querySelector(".workspace-field-label").textContent,
        value: f.querySelector(".workspace-field-value").textContent,
      }));
    // The core identity fields are each their own labelled row.
    const has = (label, value) => fields.some((f) =>
      f.label === label && String(f.value) === String(value));
    expect(has("Directory: ", "C:\\ws\\alpha")).toBe(true);
    expect(has("Data: ", "C:\\data\\alpha")).toBe(true);
    expect(has("Port: ", 8001)).toBe(true);
    // The optional worktree field renders when the entry declares it.
    expect(has("Worktree: ", "C:\\ws\\feature-worktrees")).toBe(true);
    // And only those four for the default fixture.
    expect(fields).toHaveLength(4);
  });

  it("optional field rows appear only when the entry declares them", async () => {
    const list = workspacesFixture();
    list.workspaces[0].dist_dir = "C:\\dist\\alpha";
    list.workspaces[0].launch_command = "python server.py";
    setup({ list });
    await mod.refresh();
    await flush();
    const rowsById = Object.fromEntries(
      rows().map((li) => [li.dataset.id, li]));
    const labelsOf = (row) => row.querySelectorAll(".workspace-field")
      .map((f) => f.querySelector(".workspace-field-label").textContent);
    // w1 declares all optionals; w2 declares none.
    expect(labelsOf(rowsById.w1)).toContain("Dist: ");
    expect(labelsOf(rowsById.w1)).toContain("Launch: ");
    expect(labelsOf(rowsById.w2)).not.toContain("Dist: ");
    expect(labelsOf(rowsById.w2)).not.toContain("Launch: ");
    expect(labelsOf(rowsById.w2)).toHaveLength(3);
  });

  it("the action cluster holds the grouped actions and keeps the danger styling", async () => {
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const actions = alpha.querySelector(".workspace-row-actions");
    expect(actions).toBeTruthy();
    // Every action button lives in the cluster; no field rows leak in.
    const clusterButtons = actions.querySelectorAll("button");
    expect(actions.querySelector(".workspace-field")).toBeNull();
    // The cluster holds open, start/stop, edit, delete (four visible on
    // a running row: the hidden start button is still in the tree).
    const titles = clusterButtons.map((b) => b.attributes.title);
    expect(titles.some((t) => (t || "").startsWith("Open"))).toBe(true);
    expect(titles.some((t) => (t || "").startsWith("Stop"))).toBe(true);
    expect(titles.some((t) => (t || "").startsWith("Edit"))).toBe(true);
    expect(titles.some((t) => (t || "").startsWith("Forget"))).toBe(true);
    // The dangerous actions carry the danger class.
    const stop = clusterButtons.find((b) =>
      (b.attributes.title || "").startsWith("Stop"));
    const forget = clusterButtons.find((b) =>
      (b.attributes.title || "").startsWith("Forget"));
    expect(stop.hasClass("danger")).toBe(true);
    expect(forget.hasClass("danger")).toBe(true);
    // Non-dangerous actions do not.
    const open = clusterButtons.find((b) =>
      (b.attributes.title || "").startsWith("Open"));
    expect(open.hasClass("danger")).toBe(false);
  });

  it("a running row's card carries the clickable marker class", async () => {
    setup();
    await mod.refresh();
    await flush();
    const alpha = rows().find((li) => li.dataset.id === "w1");
    const beta = rows().find((li) => li.dataset.id === "w2");
    // The marker drives the pointer-cursor affordance in CSS; w1 is
    // running (the whole card navigates), w2 stopped (inert).
    expect(alpha.hasClass("workspace-row-clickable")).toBe(true);
    expect(beta.hasClass("workspace-row-clickable")).toBe(false);
  });

  it("the page loads workspace.css for the switcher's card styling", () => {
    // The JS harness does not load CSS; assert the partial links it.
    expect(CONTROL_HTML).toContain('css/workspace.css');
  });

  // -- edit-mode explanations and change-aware layout -------------------------

  it("the edit form shows the supervision-impact context line", async () => {
    setup();
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    const context = dom.getElementById("workspace-form-context");
    expect(context).toBeTruthy();
    expect(context.hidden).toBeFalsy();
    // The reminder names the edited workspace and the start-time
    // fields whose change may need a restart.
    expect(context.textContent).toContain("alpha");
    expect(context.textContent.toLowerCase()).toContain("restart");
    for (const phrase of ["workspace directory", "dist directory",
                          "launch command", "port"]) {
      expect(context.textContent.toLowerCase()).toContain(phrase);
    }
    // Add mode has no context line: the reminder is edit-specific.
    mod.openAddForm();
    expect(dom.getElementById("workspace-form-context").hidden)
      .toBeTruthy();
    expect(mod.el.formContext.textContent).toBe("");
  });

  it("edit mode shows the same per-field hints as the add flow", async () => {
    setup();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    // The form markup is shared between modes, so every field keeps
    // its one-line hint in edit mode too (same assertions as the add
    // mode's hint test).
    const hintFor = {
      "workspace-name": "A friendly label",
      "workspace-directory": "source-code directory",
      "workspace-data-dir": "board, chats, settings, logs",
      "workspace-worktree-root": "feature worktrees",
      "workspace-dist-dir": "re-distributed build",
      "workspace-launch-command": "built-in default",
      "workspace-port": "unique across workspaces",
    };
    for (const [inputId, phrase] of Object.entries(hintFor)) {
      const input = dom.getElementById(inputId);
      let hint = null;
      const sibs = [...input.parentNode.children];
      for (const sib of sibs.slice(sibs.indexOf(input) + 1)) {
        if (hint) break;
        if (sib.hasClass("hint")) hint = sib;
      }
      expect(hint).toBeTruthy();
      expect(hint.textContent).toContain(phrase);
    }
  });

  it("edit mode marks fields as modified while they differ from the entry", async () => {
    setup();
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    const port = dom.getElementById("workspace-port");
    const dist = dom.getElementById("workspace-dist-dir");
    // Freshly opened: nothing differs from the entry yet.
    expect(port.hasClass("modified")).toBeFalsy();
    expect(dist.hasClass("modified")).toBeFalsy();
    // Editing a field marks it (the harness's direct value set does not
    // fire events, so dispatch the input event the wiring listens on).
    port.value = "9001";
    port.dispatchEvent({ type: "input" });
    expect(port.hasClass("modified")).toBe(true);
    expect(dist.hasClass("modified")).toBeFalsy();
    // Reverting the value clears the mark again.
    port.value = "8001";
    port.dispatchEvent({ type: "input" });
    expect(port.hasClass("modified")).toBeFalsy();
    // Add mode marks fields that differ from the blank baseline: a
    // filled name is modified, the untouched fields are not.
    mod.openAddForm();
    const name = dom.getElementById("workspace-name");
    expect(name.hasClass("modified")).toBeFalsy();
    name.value = "gamma";
    name.dispatchEvent({ type: "input" });
    expect(name.hasClass("modified")).toBe(true);
  });

  it("Cancel confirms before discarding unsaved edit changes", async () => {
    const confirm = confirmStub(true);
    setup({ confirm: confirm.fn });
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("workspace-port").value = "9001";
    dom.getElementById("btn-workspace-cancel").click();
    await flush(); await flush();
    // One confirmation, naming the discard, and the form closes only
    // after it is accepted.
    expect(confirm.calls).toHaveLength(1);
    expect(confirm.calls[0].toLowerCase()).toContain("unsaved");
    expect(dom.getElementById("workspace-form").hidden).toBeTruthy();
    expect(fetchMock.calls.filter((c) => c.method === "PUT"))
      .toHaveLength(0);
    // Closing the form restores the list screen.
    expect(formView().hidden).toBeTruthy();
    expect(listScreen().hidden).toBeFalsy();
  });

  it("Cancel keeps the form open when the discard is declined", async () => {
    const confirm = confirmStub(false);
    setup({ confirm: confirm.fn });
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("workspace-port").value = "9001";
    dom.getElementById("btn-workspace-cancel").click();
    await flush(); await flush();
    expect(confirm.calls).toHaveLength(1);
    expect(dom.getElementById("workspace-form").hidden).toBeFalsy();
    // The declined discard keeps the form screen up, list hidden.
    expect(formView().hidden).toBeFalsy();
    expect(listScreen().hidden).toBeTruthy();
  });

  it("Cancel with no unsaved changes closes without confirming", async () => {
    const confirm = confirmStub(true);
    setup({ confirm: confirm.fn });
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("btn-workspace-cancel").click();
    await flush(); await flush();
    // Untouched fields differ from nothing: no confirmation needed.
    expect(confirm.calls).toHaveLength(0);
    expect(dom.getElementById("workspace-form").hidden).toBeTruthy();
  });

  it("Escape closes a clean form but is ignored with unsaved changes", async () => {
    setup();
    await mod.refresh();
    await flush();
    mod.openEditForm(workspacesFixture().workspaces[0]);
    const form = dom.getElementById("workspace-form");
    // Escape reaches the document-level keydown listeners through the
    // harness's event dispatch.
    form.dispatchEvent({ type: "keydown", key: "Escape" });
    expect(form.hidden).toBeTruthy();
    // With unsaved changes Escape must not silently discard them: the
    // form stays open (the explicit Cancel path confirms instead).
    mod.openEditForm(workspacesFixture().workspaces[0]);
    dom.getElementById("workspace-port").value = "9001";
    form.dispatchEvent({ type: "keydown", key: "Escape" });
    expect(form.hidden).toBeFalsy();
  });

  it("the form is styled as a distinct panel by workspace.css", () => {
    // The JS harness does not load CSS; assert the stylesheet carries
    // the panel chrome (so the form reads as its own block, not text
    // floating above the rows) and the modified-marker rules.
    const css = fs.readFileSync(
      path.join(STATIC_DIR, "css", "workspace.css"), "utf-8");
    const formBlock = css.match(/\.workspace-form\s*\{[^}]*\}/);
    expect(formBlock).toBeTruthy();
    expect(formBlock[0]).toContain("border");
    expect(formBlock[0]).toContain("background");
    expect(css).toContain(".workspace-form .modified");
    expect(css).toContain(".workspace-form .modified + .hint::after");
  });

  // -- icon conventions -------------------------------------------------------

  it("every icon-only button carries title + aria-label, svg via html/innerHTML only", async () => {
    setup();
    await mod.refresh();
    await flush();
    const iconButtons = [...dom.querySelectorAll("button.icon-only")];
    for (const btn of iconButtons) {
      expect(btn.attributes.title).toBeTruthy();
      expect(btn.attributes["aria-label"]).toBeTruthy();
    }
    // The plus icon on the Add button is painted via innerHTML concat
    // (the trusted-markup pattern), never as a text node.
    const add = dom.getElementById("btn-add-workspace");
    expect(add.innerHTML).toContain("<svg");
  });
});

run();
