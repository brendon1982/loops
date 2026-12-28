// Tests for the add form's Quick add mode: the mode switch (add mode
// only), the quick-add containers, the name+folder-only validation and
// payload, and the quick-add create's outcome — the form closes,
// the registry refreshes and the list screen carries the confirmation
// plus a success toast. Advanced field behavior lives in
// workspaces-form.test.js and workspaces-form-edit.test.js; shared
// boot/fixtures live in workspaces-test-helpers.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");
const { workspacesFixture, formView, listScreen, message,
        visibleMessage, confirmStub } = acc;

describe("Workspaces switcher view: quick add mode", () => {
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
    dom = acc.dom; ctx = acc.ctx; mod = acc.mod; fetchMock = acc.fetchMock;
    return m;
  };

  // The created entry the mock server stores: the concrete data dir
  // and port the server derived from name + workspace directory.
  const CREATED = Object.assign({}, workspacesFixture().workspaces[0],
    { id: "w3", name: "gamma", workspace_directory: "C:\\ws\\gamma",
      data_dir: "C:\\ws\\gamma\\data", port: 8003 });

  // The mock 201 create response, plus the list route returning the
  // created entry so the refresh after the create shows its row.
  function quickAddRoutes(overrides) {
    return { extraRoutes: [
      { method: "POST", url: "/api/workspaces", status: 201,
        body: Object.assign({}, CREATED, overrides || {}) },
    ] };
  }

  function postCreates() {
    return fetchMock.calls
      .filter((c) => c.method === "POST" && c.url === "/api/workspaces");
  }

it("add opens in Quick add: switch visible, quick active, full controls hidden", async () => {
  setup();
  mod.openAddForm();
  const switchEl = dom.getElementById("workspace-add-mode-switch");
  const quick = dom.getElementById("btn-add-mode-quick");
  const full = dom.getElementById("btn-add-mode-full");
  expect(switchEl.hidden).toBeFalsy();
  expect(quick).toBeTruthy();
  expect(full).toBeTruthy();
  // The active mode is marked via aria-pressed on both buttons.
  expect(quick.getAttribute("aria-pressed")).toBe("true");
  expect(full.getAttribute("aria-pressed")).toBe("false");
  // The switch is a tab row (board-dialog convention): the active
  // tab carries the .active class, the other does not.
  expect(switchEl.hasClass("workspace-add-mode")).toBeTruthy();
  expect(quick.hasClass("tab")).toBeTruthy();
  expect(full.hasClass("tab")).toBeTruthy();
  expect(quick.hasClass("active")).toBeTruthy();
  expect(full.hasClass("active")).toBeFalsy();
  expect(mod.isQuickAdd()).toBe(true);
  // The Advanced containers are hidden, and the directory label is
  // the same in both modes (no per-mode reword). The field is a
  // <stylized-field>, so the label lives in its shadow DOM.
  expect(dom.getElementById("workspace-full-controls").hidden).toBe(true);
  expect(dom.getElementById("workspace-identity-full").hidden).toBe(true);
  expect(dom.getElementById("workspace-directory")
    .shadowRoot.querySelector("label").textContent)
    .toBe("Workspace directory");
  // There is no resolved-values block anywhere in the markup: the
  // create's outcome is the list, not a result state.
  expect(dom.getElementById("workspace-resolved")).toBeFalsy();
});

it("switching to Advanced flips the containers and pressed marks", async () => {
  setup();
  mod.openAddForm();
  dom.getElementById("btn-add-mode-full").click();
  expect(mod.isQuickAdd()).toBe(false);
  const quick = dom.getElementById("btn-add-mode-quick");
  const full = dom.getElementById("btn-add-mode-full");
  expect(quick.getAttribute("aria-pressed")).toBe("false");
  expect(full.getAttribute("aria-pressed")).toBe("true");
  // The active tab swaps with the mode.
  expect(full.hasClass("active")).toBeTruthy();
  expect(quick.hasClass("active")).toBeFalsy();
  expect(dom.getElementById("workspace-full-controls").hidden).toBeFalsy();
  expect(dom.getElementById("workspace-identity-full").hidden).toBeFalsy();
  // The directory label never changes between modes (the field is a
  // <stylized-field>; its label lives in the shadow DOM).
  expect(dom.getElementById("workspace-directory")
    .shadowRoot.querySelector("label").textContent)
    .toBe("Workspace directory");
  // Switching back restores quick add, including its active tab.
  quick.click();
  expect(mod.isQuickAdd()).toBe(true);
  expect(dom.getElementById("workspace-full-controls").hidden).toBe(true);
  expect(quick.hasClass("active")).toBeTruthy();
  expect(full.hasClass("active")).toBeFalsy();
});

it("edit mode has no mode switch and shows the full controls", async () => {
  setup();
  await mod.refresh();
  await flush();
  mod.openEditForm(workspacesFixture().workspaces[0]);
  expect(dom.getElementById("workspace-add-mode-switch").hidden).toBe(true);
  expect(mod.isQuickAdd()).toBe(false);
  expect(dom.getElementById("workspace-full-controls").hidden).toBeFalsy();
  expect(dom.getElementById("workspace-identity-full").hidden).toBeFalsy();
});

it("quick-add submit posts ONLY name and workspace_directory", async () => {
  setup(quickAddRoutes());
  dom.getElementById("btn-add-workspace").click();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  // Values typed into hidden full-control fields must not leak in.
  dom.getElementById("workspace-data-dir").value = "D:\\should-not-send";
  dom.getElementById("workspace-port").value = "9999";
  dom.getElementById("workspace-dist-dir").value = "C:\\dist\\nope";
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush(); await flush();
  const creates = postCreates();
  expect(creates).toHaveLength(1);
  const sent = JSON.parse(creates[0].options.body);
  // The payload is EXACTLY the two quick-add keys.
  expect(Object.keys(sent).sort()).toEqual(
    ["name", "workspace_directory"]);
  expect(sent.name).toBe("gamma");
  expect(sent.workspace_directory).toBe("C:\\ws\\gamma");
});

it("a successful create closes the form and reports on the list", async () => {
  const deps = confirmStub(true);
  const fixture = workspacesFixture();
  fixture.workspaces.push(Object.assign({}, CREATED));
  setup(Object.assign(quickAddRoutes(),
    { list: fixture, confirm: deps.fn }));
  dom.getElementById("btn-add-workspace").click();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush(); await flush();
  // There is no result screen: the form closes and the list screen is
  // back, with no discard confirmation on the way (the save landed).
  expect(postCreates()).toHaveLength(1);
  expect(dom.getElementById("workspace-form").hidden).toBeTruthy();
  expect(formView().hidden).toBeTruthy();
  expect(listScreen().hidden).toBeFalsy();
  expect(deps.calls).toHaveLength(0);
  // The list surface carries the confirmation: the refreshed row for
  // the created entry shows the server-derived data directory and port
  // (they are never rendered in a result state of their own).
  const created = acc.rows().find((li) => li.dataset.id === "w3");
  expect(created).toBeTruthy();
  expect(created.textContent).toContain("gamma");
  expect(created.textContent).toContain("C:\\ws\\gamma\\data");
  expect(created.textContent).toContain("8003");
  // The confirmation also toasts (the outcome is the point of a
  // create — docs/error-surfacing.md rule 3).
  expect(acc.toastTexts).toEqual(['Workspace "gamma" added.']);
  expect(acc.toastCards[0].hasClass("success")).toBeTruthy();
  // No error styling survives on either span: the toast is the
  // channel that carries the outcome.
  expect(message().hasClass("error")).toBeFalsy();
  expect(dom.getElementById("workspace-form-message")
    .hasClass("error")).toBeFalsy();
});

it("a fresh add after a create is a clean blank form", async () => {
  setup(quickAddRoutes());
  dom.getElementById("btn-add-workspace").click();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush(); await flush();
  // The create landed on the list; reopening the form starts a fresh
  // add: nothing disabled, the title back to Add workspace, and the
  // fields blank again.
  dom.getElementById("btn-add-workspace").click();
  const nameField = dom.getElementById("workspace-name");
  expect(nameField.disabled).toBe(false);
  expect(nameField.control.disabled).toBe(false);
  expect(dom.getElementById("workspace-directory").disabled).toBe(false);
  expect(dom.getElementById("workspace-name").value).toBe("");
  expect(dom.getElementById("workspace-directory").value).toBe("");
  expect(mod.isQuickAdd()).toBe(true);
  expect(dom.getElementById("workspace-form-title").textContent)
    .toBe("Add workspace");
  // The save button carries no text label of its own: its accessible
  // name is the icon button's title/aria-label.
  const save = dom.getElementById("btn-workspace-save");
  expect(save.getAttribute("aria-label")).toBeTruthy();
});

it("mode switching preserves typed values; a fresh add resets to quick", async () => {
  setup();
  mod.openAddForm();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  // The field elements are shared across modes: switching to full and
  // back never loses the typed values.
  dom.getElementById("btn-add-mode-full").click();
  expect(dom.getElementById("workspace-name").value).toBe("gamma");
  expect(dom.getElementById("workspace-directory").value)
    .toBe("C:\\ws\\gamma");
  dom.getElementById("btn-add-mode-quick").click();
  expect(dom.getElementById("workspace-name").value).toBe("gamma");
  expect(mod.isQuickAdd()).toBe(true);
  // A fresh add always opens in quick mode, with the resolved-values
  // block cleared and hidden.
  dom.getElementById("btn-add-mode-full").click();
  mod.openAddForm();
  expect(mod.isQuickAdd()).toBe(true);
  expect(mod.state.addMode).toBe("quick");
  expect(dom.getElementById("workspace-name").value).toBe("");
});

it("quick-add validation covers only name and folder", async () => {
  setup();
  await flush();
  mod.openAddForm();
  // Empty name still validates in quick mode.
  dom.getElementById("btn-workspace-save").click();
  await flush();
  expect(visibleMessage().textContent).toContain("Name");
  // The failure also toasts and marks the name field (the same
  // three-channel answer the full form gives).
  expect(acc.toastTexts).toEqual(["Name must not be empty."]);
  expect(dom.getElementById("workspace-name").error)
    .toBe("Name must not be empty.");
  dom.getElementById("workspace-name").value = "gamma";
  // A relative folder is rejected in quick mode.
  dom.getElementById("workspace-directory").value = "relative/dir";
  dom.getElementById("btn-workspace-save").click();
  await flush();
  expect(visibleMessage().textContent).toContain("absolute path");
  expect(dom.getElementById("workspace-name").error).toBe("");
  expect(dom.getElementById("workspace-directory").error)
    .toContain("absolute path");
  expect(postCreates()).toHaveLength(0);
  // Hidden full-control fields with invalid values do NOT block: the
  // create posts.
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("workspace-data-dir").value = "relative/data";
  dom.getElementById("workspace-port").value = "not-a-number";
  dom.getElementById("workspace-dist-dir").value = "relative/dist";
  dom.getElementById("workspace-launch-command")
    .value = 'python "server.py"';
  // The default mock has no POST route; the create fails at fetch,
  // but validation must have passed (no client-side message).
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush();
  expect(postCreates()).toHaveLength(1);
  expect(visibleMessage().textContent).not.toContain("Dist directory");
  // The earlier deliberate marks cleared on the way: a re-submit
  // clears every field before marking the new offender (the name
  // mark is gone), and the fake DOM's .value setter does not fire
  // input events, so the workspaceDirectory mark needs an explicit
  // input dispatch — what fixing the value means in a real browser.
  const dirHost = dom.getElementById("workspace-directory");
  dirHost.control.dispatchEvent({ type: "input" });
  expect(dirHost.error).toBe("");
  // The hidden fields were never flagged: this create added no field
  // error. Its fetch failure (the mock has no POST route) surfaces on
  // both channels: the error toast plus the status line
  // (docs/error-surfacing.md).
  expect(acc.toastTexts).toHaveLength(3);
  expect(acc.toastTexts[2]).toContain("/api/workspaces");
  expect(visibleMessage().hasClass("error")).toBeTruthy();
  for (const id of ["workspace-name", "workspace-directory",
                    "workspace-data-dir", "workspace-port",
                    "workspace-dist-dir", "workspace-launch-command"]) {
    expect(dom.getElementById(id).error).toBe("");
  }
});

});

run();