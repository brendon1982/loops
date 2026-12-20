// Tests for the control plane's switcher view's add/edit form screen:
// the blank/prefilled forms, per-field hints and example lines, data
// dir / port suggestions, dirty tracking and modified marks, client-side
// validation, cancel/close/Escape handling, and the create/edit submit
// payloads.
//
// Split from the former monolithic workspaces.test.js by surface area;
// shared boot/fixtures live in workspaces-test-helpers.js. Every test
// moved verbatim.

const { describe, it, expect, installFetch, flush, run } = require("./harness.js");
const { STATIC_DIR } = require("./load.js");
const acc = require("./workspaces-test-helpers.js");
const fs = require("fs");
const path = require("path");
const { workspacesFixture,
  formView, listScreen, message, visibleMessage, confirmStub, rows } = acc;

describe("Workspaces switcher view: add / edit form", () => {
  let setup = acc.setup;
  // Per-boot accessors: setup() (workspaces-test-helpers.js) refills
  // these getters' backing state on every call; reading them inside
  // each test (not at import time) is what keeps them in sync with
  // boot.
  let dom = acc.dom, ctx = acc.ctx, mod = acc.mod,
    fetchMock = acc.fetchMock;
  const _setup = setup;
  setup = (options) => {
    const m = _setup(options);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM (matches
    // the original single-file semantics).
    dom = acc.dom; ctx = acc.ctx; mod = acc.mod; fetchMock = acc.fetchMock;
    return m;
  };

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
});

run();
