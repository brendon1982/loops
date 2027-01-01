// Tests for the control plane's switcher view's add-form flow: the
// blank form, per-field hints and example lines, data dir / port
// suggestions, client-side validation, cancel/close/back affordances,
// and the create submit payloads. Edit-mode behavior lives in
// workspaces-form-edit.test.js; row navigation in
// workspaces-row-nav.test.js.
//
// Split from the former monolithic workspaces.test.js by surface area;
// shared boot/fixtures live in workspaces-test-helpers.js. Every test
// moved verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const { STATIC_DIR } = require("./load.js");
const acc = require("./workspaces-test-helpers.js");
const fs = require("fs");
const path = require("path");
const { workspacesFixture,
  formView, listScreen, message, visibleMessage, confirmStub } = acc;

describe("Workspaces switcher view: add form, validation and screen flow", () => {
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

// -- add form / validation / close ------------------------------------------------------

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
  // This test exercises the FULL control field set; the add form
  // defaults to quick add, so switch first.
  dom.getElementById("btn-add-mode-full").click();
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
    const field = dom.getElementById(inputId);
    expect(field).toBeTruthy();
    // The field is a <stylized-field>: the hint is the component's
    // shadow-DOM .hint node, rendered from its hint attribute.
    const hint = field.shadowRoot.querySelector(".hint");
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
    const field = dom.getElementById(inputId);
    expect(field).toBeTruthy();
    // The example is the component's shadow-DOM .hint-example node,
    // rendered from its example attribute — a separate node from the
    // prose .hint, so the two lines coexist on one field.
    const hint = field.shadowRoot.querySelector(".hint");
    expect(hint).toBeTruthy();
    const exampleNode = field.shadowRoot.querySelector(".hint-example");
    expect(exampleNode).toBeTruthy();
    expect(exampleNode).not.toBe(hint);
    expect(exampleNode.textContent).toContain(example);
  }
});

it("example lines are styled distinctly from the prose hints by stylized-field.css", () => {
  // The JS harness does not load CSS; assert the component's sheet
  // gives the example part a distinct treatment (muted monospace) so
  // examples read as examples, not instructions, and that the
  // modified-marker suffix still targets only the prose hint part.
  // (The form's fields are <stylized-field> elements, so the example
  // styling lives in the component's sheet, not workspace.css.)
  const css = fs.readFileSync(
    path.join(STATIC_DIR, "css", "stylized-field.css"), "utf-8");
  const exampleBlock = css.match(
    /stylized-field::part\(example\)\s*\{[^}]*\}/);
  expect(exampleBlock).toBeTruthy();
  expect(exampleBlock[0]).toContain("monospace");
  expect(exampleBlock[0]).toContain("var(--muted)");
  // The modified suffix rule targets the hint part, not the example
  // part, so the two lines coexist on a modified field. The marker
  // effect itself is asserted in stylized-field.test.js.
  expect(css).toContain("stylized-field.modified::part(hint)::after");
});

it("add mode suggests a data dir and free port for empty fields", async () => {
  setup();
  // Let the boot refresh populate state.entries (ports 8001/8002).
  await mod.refresh();
  await flush();
  mod.openAddForm();
  // Suggestions fill the full-control fields, so switch off quick add.
  dom.getElementById("btn-add-mode-full").click();
  const dirField = dom.getElementById("workspace-directory");
  const dataField = dom.getElementById("workspace-data-dir");
  const portField = dom.getElementById("workspace-port");
  dirField.value = "C:\\ws\\gamma";
  // The suggestion pass runs on both blur and change; the harness's
  // blur() does not fire listeners, so dispatch the event directly.
  dirField.control.dispatchEvent({ type: "blur" });
  expect(dataField.value).toBe("C:\\ws\\gamma\\data");
  expect(portField.value).toBe("8000");
  // The registry's ports (8001, 8002) count as taken.
  expect(mod.suggestPort()).toBe("8000");
  dirField.value = "C:\\ws\\delta";
  portField.value = "";
  dirField.control.dispatchEvent({ type: "change" });
  expect(portField.value).toBe("8000");
  expect(dataField.value).toBe("C:\\ws\\gamma\\data");
});

it("suggestions never overwrite typed input", async () => {
  setup();
  await mod.refresh();
  await flush();
  mod.openAddForm();
  // The suggestion pass fills full-control fields: switch off quick
  // add first.
  dom.getElementById("btn-add-mode-full").click();
  const dirField = dom.getElementById("workspace-directory");
  dirField.value = "C:\\ws\\gamma";
  // The user typed their own data dir and port BEFORE leaving the
  // directory field: both must survive the suggestion pass untouched.
  dom.getElementById("workspace-data-dir").value = "D:\\my-data";
  dom.getElementById("workspace-port").value = "9100";
  dirField.control.dispatchEvent({ type: "blur" });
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

it("a failed save surfaces a toast alongside the status line", async () => {
  setup({ extraRoutes: [
    { method: "POST", url: "/api/workspaces", status: 500,
      body: { error: "registry write failed" } }] });
  await flush();
  mod.openAddForm();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush();
  // The line stays as the per-surface secondary channel ...
  expect(visibleMessage().textContent).toContain("registry write failed");
  expect(visibleMessage().hasClass("error")).toBeTruthy();
  // ... and the failure also toasts (docs/error-surfacing.md).
  expect(acc.toastTexts[0]).toContain("registry write failed");
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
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

it("the title is the back affordance, left of the header's action cluster", async () => {
  // The screen title doubles as the back affordance: a button
  // wrapping the h2 (not a separate Back button), sitting at the left
  // end of the header with the Save/Cancel cluster to its right.
  setup();
  mod.openAddForm();
  const back = dom.getElementById("btn-workspace-back");
  expect(back).toBeTruthy();
  // The harness's element querySelectorAll does not support tag
  // selectors; check the child directly instead.
  expect(back.children.length).toBe(1);
  expect(back.children[0].tagName).toBe("H2");
  // The harness DOM has no closest(): walk the parents by hand.
  let node = back;
  while (node && !(node.hasClass && node.hasClass("panel-header"))) {
    node = node.parentNode;
  }
  expect(node).toBeTruthy();
  const cluster = dom.getElementById("workspace-form-controls");
  expect(cluster).toBeTruthy();
  expect(cluster.hasClass("btn-cluster")).toBeTruthy();
  expect(cluster.parentNode).toBe(node);
  // The title comes first, the cluster second.
  expect([...node.children].indexOf(back)
    < [...node.children].indexOf(cluster)).toBe(true);
  // The cluster holds exactly the form's two actions.
  const buttons = [...cluster.children].filter((c) => c.tagName === "BUTTON");
  expect(buttons).toHaveLength(2);
  expect(buttons[0].attributes.id).toBe("btn-workspace-save");
  expect(buttons[1].attributes.id).toBe("btn-workspace-cancel");
  // No standalone "Back" text button remains: the only back affordance
  // in the header is the title itself.
  expect(back.textContent).not.toContain("Back");
});

it("the header actions are icon-only buttons with accessible names", async () => {
  // The settings screen's idiom: both form actions are icon-only
  // buttons in the header cluster, each with title + aria-label (the
  // accessible name; icons.js rule) and its icon painted by the module
  // through the innerHTML + .icon guard pattern.
  setup();
  mod.openAddForm();
  const save = dom.getElementById("btn-workspace-save");
  const cancel = dom.getElementById("btn-workspace-cancel");
  expect(save.getAttribute("type")).toBe("submit");
  expect(cancel.getAttribute("type")).toBe("button");
  for (const button of [save, cancel]) {
    expect(button.hasClass("icon-only")).toBe(true);
    expect(button.getAttribute("title")).toBeTruthy();
    expect(button.getAttribute("aria-label")).toBeTruthy();
    // No text label: the glyph plus the accessible name is all.
    expect(button.textContent.trim()).toBe("");
    expect(button.querySelector(".icon")).toBeTruthy();
  }
  // Cancel discards the form's edits, so it reads as destructive.
  expect(cancel.classList.contains("danger")).toBeTruthy();
  expect(save.classList.contains("danger")).toBeFalsy();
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
  // Advanced field set (the add form defaults to quick add).
  dom.getElementById("btn-add-mode-full").click();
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

it("the form validates the optional fields' shape client-side", async () => {
  setup();
  // Let the boot refreshes settle: they end with setMessage("") and
  // would otherwise race with the validation messages below.
  await flush();
  mod.openAddForm();
  // This test validates the full-control fields' shape; quick add
  // skips them entirely (see workspaces-form-quick-add.test.js).
  dom.getElementById("btn-add-mode-full").click();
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
  // The server's refusal also toasts (docs/error-surfacing.md).
  expect(acc.toastTexts[0]).toContain("already exists");
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
  // The form stays open so the user can correct the entry.
  expect(dom.getElementById("workspace-form").hidden).toBeFalsy();
});

});

run();
