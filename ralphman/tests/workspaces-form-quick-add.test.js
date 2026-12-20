// Tests for the add form's Quick add mode: the mode switch (add mode
// only), the quick-add containers and reworded directory label, the
// name+folder-only validation and payload, and the quick-add create's
// "created" state — the form stays open with the resolved data dir /
// port readable in the expanded Advanced disclosure until Done
// returns to the list. Full-control field behavior lives in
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

  // The mock 201 create response: the stored entry the server returns,
  // including the concrete data_dir and port it resolved.
  function quickAddRoutes(overrides) {
    return { extraRoutes: [
      { method: "POST", url: "/api/workspaces", status: 201,
        body: Object.assign({}, workspacesFixture().workspaces[0],
          { id: "w3", name: "gamma", workspace_directory: "C:\\ws\\gamma",
            data_dir: "C:\\ws\\gamma\\data", port: 8003 },
          overrides || {}) },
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
  expect(quick.hasClass("workspace-add-tab")).toBeTruthy();
  expect(full.hasClass("workspace-add-tab")).toBeTruthy();
  expect(quick.hasClass("active")).toBeTruthy();
  expect(full.hasClass("active")).toBeFalsy();
  expect(mod.isQuickAdd()).toBe(true);
  // The full-control containers are hidden; the quick-add directory
  // label is reworded.
  expect(dom.getElementById("workspace-full-controls").hidden).toBe(true);
  expect(dom.getElementById("workspace-identity-full").hidden).toBe(true);
  expect(dom.getElementById("workspace-directory-label").textContent)
    .toBe("Workspace folder");
  // The Advanced disclosure exists, is collapsed and empty.
  const advanced = dom.getElementById("workspace-advanced");
  expect(advanced.hidden).toBeFalsy();
  expect(advanced.open).toBeFalsy();
  expect(dom.getElementById("workspace-advanced-resolved").textContent)
    .toBe("");
});

it("switching to Full control flips the containers, label and pressed marks", async () => {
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
  expect(dom.getElementById("workspace-directory-label").textContent)
    .toBe("Workspace directory");
  // The quick-add-only disclosure is hidden in full mode.
  expect(dom.getElementById("workspace-advanced").hidden).toBe(true);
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
  expect(dom.getElementById("workspace-directory-label").textContent)
    .toBe("Workspace directory");
  expect(dom.getElementById("workspace-advanced").hidden).toBe(true);
});

it("quick-add submit posts ONLY name and workspace_directory, then the created state shows the resolved values", async () => {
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
  // The form STAYS OPEN as the created state: the user is still on
  // the form screen, not bounced back to the list.
  expect(dom.getElementById("workspace-form").hidden).toBeFalsy();
  expect(formView().hidden).toBeFalsy();
  expect(listScreen().hidden).toBeTruthy();
  // The created state's chrome: the title announces the result, the
  // save button is Done, Cancel is gone (Done is the only exit).
  expect(dom.getElementById("workspace-form-title").textContent)
    .toBe("Workspace added");
  expect(dom.getElementById("btn-workspace-save").textContent)
    .toBe("Done");
  expect(dom.getElementById("btn-workspace-cancel").hidden).toBe(true);
  // The fields went inert so the values cannot be edited in place.
  expect(dom.getElementById("workspace-name").disabled).toBe(true);
  expect(dom.getElementById("workspace-directory").disabled).toBe(true);
  // The Advanced disclosure is EXPANDED — the values are readable
  // without any click.
  const advanced = dom.getElementById("workspace-advanced");
  expect(advanced.hidden).toBeFalsy();
  expect(advanced.open).toBe(true);
  // The resolved data dir and port render into the disclosure.
  const resolved = dom.getElementById("workspace-advanced-resolved");
  expect(resolved.textContent).toContain("C:\\ws\\gamma\\data");
  expect(resolved.textContent).toContain("8003");
  expect(resolved.querySelectorAll("div")).toHaveLength(2);
  expect(resolved.querySelectorAll("div")[0].textContent)
    .toContain("Data directory");
  expect(resolved.querySelectorAll("div")[1].textContent)
    .toContain("Port");
  // The success message points at the Advanced section, which now
  // HAS content on screen.
  expect(visibleMessage().textContent).toContain("gamma");
  expect(visibleMessage().textContent).toContain("Advanced");
  expect(visibleMessage().hasClass("error")).toBeFalsy();
});

it("the created state's Done returns to the list; the next add resets it", async () => {
  setup(quickAddRoutes());
  dom.getElementById("btn-add-workspace").click();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush(); await flush();
  // The created state is up: the resolved values are on screen.
  expect(dom.getElementById("workspace-advanced").open).toBe(true);
  // Done (the save button) closes the form straight back to the list
  // — the created state is never dirty, so no discard confirmation.
  const deps = confirmStub(true);
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush();
  expect(postCreates()).toHaveLength(1);
  expect(dom.getElementById("workspace-form").hidden).toBeTruthy();
  expect(formView().hidden).toBeTruthy();
  expect(listScreen().hidden).toBeFalsy();
  expect(deps.calls).toHaveLength(0);
  // A fresh add resets the created state: enabled fields, Add label,
  // Cancel visible, and the disclosure cleared and collapsed.
  dom.getElementById("btn-add-workspace").click();
  expect(dom.getElementById("workspace-name").disabled).toBe(false);
  expect(dom.getElementById("btn-workspace-save").textContent)
    .toBe("Add");
  expect(dom.getElementById("btn-workspace-cancel").hidden).toBe(false);
  expect(dom.getElementById("workspace-advanced").open).toBeFalsy();
  expect(dom.getElementById("workspace-advanced-resolved").textContent)
    .toBe("");
  expect(dom.getElementById("workspace-form-title").textContent)
    .toBe("Add workspace");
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
  // A fresh add always opens in quick mode, with the disclosure
  // cleared and collapsed.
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
  dom.getElementById("workspace-name").value = "gamma";
  // A relative folder is rejected in quick mode.
  dom.getElementById("workspace-directory").value = "relative/dir";
  dom.getElementById("btn-workspace-save").click();
  await flush();
  expect(visibleMessage().textContent).toContain("absolute path");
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
});

});

run();