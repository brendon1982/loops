"use strict";

// Switcher list screen: nav/registration, row rendering, navigation to
// a running workspace's UI, and row actions with their confirm prompts.

const { describe, it, expect, installFetch, flush, run } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");
const { workspacesFixture, statusFixture, CONTROL_HTML,
  rows, placeholder, button, message, confirmStub } = acc;

describe("Workspaces switcher view: list screen", () => {
  let setup = acc.setup;
  // Per-boot accessors, refreshed by the setup() wrapper below so they
  // track setup()'s backing state.
  let dom = acc.dom, ctx = acc.ctx, mod = acc.mod, fetchMock = acc.fetchMock;
  const _setup = setup;
  setup = (options) => {
    const m = _setup(options);
    dom = acc.dom; ctx = acc.ctx; mod = acc.mod; fetchMock = acc.fetchMock;
    return m;
  };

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
  // The confirm button is labelled for the action, not the dialog's
  // destructive default.
  expect(confirm.options.confirmLabel).toBe("Stop");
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
  expect(confirm.options.confirmLabel).toBe("Stop");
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

it("a stopped row opts back to the default cursor via the shared marker", async () => {
  setup();
  await mod.refresh();
  await flush();
  const alpha = rows().find((li) => li.dataset.id === "w1");
  const beta = rows().find((li) => li.dataset.id === "w2");
  // The shared .card-row class carries cursor: pointer by default;
  // .cursor-default (components.css) flips it back. w1 is running
  // (the whole card navigates, pointer stays); w2 stopped (inert).
  expect(alpha.hasClass("card-row")).toBe(true);
  expect(alpha.hasClass("cursor-default")).toBe(false);
  expect(beta.hasClass("card-row")).toBe(true);
  expect(beta.hasClass("cursor-default")).toBe(true);
});

it("each row carries the shared interactable-card classes", async () => {
  setup();
  await mod.refresh();
  await flush();
  // The row treatment is the shared concept (components.css): the
  // .card-row display flip plus the .interact-card chrome, not a
  // workspace-specific row class.
  for (const row of rows()) {
    expect(row.hasClass("card-row")).toBe(true);
    expect(row.hasClass("interact-card")).toBe(true);
  }
});

it("the page loads workspace.css for the switcher's card styling", () => {
  // The JS harness does not load CSS; assert the partial links it.
  expect(CONTROL_HTML).toContain('css/workspace.css');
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
