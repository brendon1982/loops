// Tests for the workspaces view's single-visible-message invariant:
// the list panel and the form screen each carry their own status line
// (the form's inside its scroll region), and exactly one message is
// ever visible — a write blanks the hidden sibling span, so a message
// can never bleed across a screen transition (the reported bug: the
// edit form opening with a stale "added ..." line from the list).
// Shared boot/fixtures live in workspaces-test-helpers.js; the
// quick-add flow itself is covered by
// workspaces-form-quick-add.test.js.

const { describe, it, expect, flush, run, installFetch } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");
const { workspacesFixture, message, formView,
        listScreen, visibleMessage } = acc;

describe("Workspaces switcher view: message lifecycle", () => {
  let setup = acc.setup;
  // Per-boot accessors: setup() (workspaces-test-helpers.js) refills
  // these getters' backing state on every call; reading them inside
  // each test (not at import time) is what keeps them in sync with
  // boot.
  let dom = acc.dom, mod = acc.mod, fetchMock = acc.fetchMock;
  const _setup = setup;
  setup = (options) => {
    const m = _setup(options);
    dom = acc.dom; mod = acc.mod; fetchMock = acc.fetchMock;
    return m;
  };

  // The mock 201 create response: the stored entry the server returns,
  // including the concrete data_dir and port it resolved.
  function quickAddRoutes() {
    return { extraRoutes: [
      { method: "POST", url: "/api/workspaces", status: 201,
        body: Object.assign({}, workspacesFixture().workspaces[0],
          { id: "w3", name: "gamma", workspace_directory: "C:\\ws\\gamma",
            data_dir: "C:\\ws\\gamma\\data", port: 8003 }) },
    ] };
  }

  // Boot with the list route shadowed by a failing one (the
  // replace-the-whole-mock pattern from workspaces-list.test.js),
  // then refresh: the failed fetch lands its error on the LIST
  // screen's line — the natural way to hold a message there. The
  // boot refreshes (nav onShow) settle first: they end with
  // setMessage("") and would otherwise race this test's message.
  // Returns the list line's text.
  async function bootWithErrorOnList() {
    setup();
    await flush();
    fetchMock.restore();
    fetchMock = installFetch([
      { method: "GET", url: "/api/workspaces", status: 500,
        body: { error: "registry down" } },
    ]);
    await mod.refresh();
    await flush();
    return message().textContent;
  }

  it("opening the edit form after a list message shows an empty form message line", async () => {
    const listText = await bootWithErrorOnList();
    expect(listText).toContain("registry down");
    // The reported bug shape: edit any workspace while the list's
    // line carries text — the form must open with an EMPTY line.
    mod.openEditForm(workspacesFixture().workspaces[0]);
    expect(formView().hidden).toBeFalsy();
    expect(listScreen().hidden).toBeTruthy();
    expect(visibleMessage().hidden).toBe(true);
    expect(visibleMessage().textContent).toBe("");
    // The list's line is blanked too: no message survives the
    // transition on either span.
    expect(message().textContent).toBe("");
  });

  it("a message written on the form screen never appears on the list after a save", async () => {
    setup(quickAddRoutes());
    // The boot refresh settles first: it ends with setMessage("") and
    // would otherwise race the message this test writes.
    await flush();
    dom.getElementById("btn-add-workspace").click();
    // A failed save leaves its error on the FORM's line while the form
    // is open — the natural way to hold a message there.
    dom.getElementById("btn-workspace-save").click();
    await flush();
    expect(visibleMessage().textContent).toContain("Name");
    // The successful create closes the form: the failure line must not
    // survive on either span.
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    expect(listScreen().hidden).toBeFalsy();
    expect(message().hasClass("error")).toBeFalsy();
    // The form's line is blanked on the way back, so reopening the
    // form can never inherit it.
    const formMsg = dom.getElementById("workspace-form-message");
    expect(formMsg.textContent).toBe("");
    mod.openAddForm();
    expect(visibleMessage().textContent).toBe("");
    mod.closeForm();
    await flush();
  });

  it("a create's confirmation lands on the list surface, not the form's line", async () => {
    const fixture = workspacesFixture();
    fixture.workspaces.push({ id: "w3", name: "gamma",
      workspace_directory: "C:\\ws\\gamma",
      data_dir: "C:\\ws\\gamma\\data", port: 8003 });
    setup(Object.assign(quickAddRoutes(), { list: fixture }));
    dom.getElementById("btn-add-workspace").click();
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    // Guard against over-clearing: the create's confirmation is the
    // success toast naming the workspace, and the form screen is gone.
    expect(formView().hidden).toBeTruthy();
    expect(acc.toastTexts).toEqual(['Workspace "gamma" added.']);
    expect(acc.toastCards[0].hasClass("success")).toBeTruthy();
    // Neither status line carries an error: the outcome is not a
    // failure, and the list's line stays free of it.
    expect(message().hasClass("error")).toBeFalsy();
    // The refreshed list carries the new row instead: the server-
    // derived data directory and port live in it, not in a result
    // state of their own.
    const created = acc.rows().find((li) => li.dataset.id === "w3");
    expect(created).toBeTruthy();
    expect(created.textContent).toContain("gamma");
  });

  it("validation errors blank the list span; closing back to the list starts clean", async () => {
    setup();
    await mod.refresh();
    await flush();
    mod.openAddForm();
    // A failed validation lands on the form's line and blanks the
    // list's (the single-visible invariant).
    dom.getElementById("btn-workspace-save").click();
    await flush();
    expect(visibleMessage().textContent).toContain("Name");
    expect(message().textContent).toBe("");
    // Cancel closes back to the list with no confirmation message:
    // the form's line is hidden and the list's line starts empty.
    mod.cancelForm();
    await flush();
    expect(listScreen().hidden).toBeFalsy();
    const formMsg = dom.getElementById("workspace-form-message");
    expect(formMsg.hidden).toBe(true);
    expect(message().textContent).toBe("");
  });

});

run();