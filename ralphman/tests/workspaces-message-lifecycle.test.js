// Tests for the workspaces view's single-visible-message invariant:
// the list panel and the form screen each carry their own header
// message span, and exactly one message is ever visible — a write
// blanks the hidden sibling span, so a message can never bleed across
// a screen transition (the reported bug: the edit form opening with a
// stale "added ..." line from the list). Shared boot/fixtures live in
// workspaces-test-helpers.js; the quick-add flow itself is covered by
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

  it("a message written on the form screen never appears on the list after Done", async () => {
    setup(quickAddRoutes());
    dom.getElementById("btn-add-workspace").click();
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    // The created state holds the confirmation on the form's line.
    expect(visibleMessage().textContent).toContain("gamma");
    // Done returns to the list: the confirmation must not survive on
    // either span.
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush();
    expect(listScreen().hidden).toBeFalsy();
    expect(message().hidden).toBe(true);
    expect(message().textContent).toBe("");
    // The form's line is blanked on the way back, so reopening the
    // form can never inherit it.
    const formMsg = dom.getElementById("workspace-form-message");
    expect(formMsg.hidden).toBe(true);
    expect(formMsg.textContent).toBe("");
  });

  it("the quick-add created-state screen still shows the confirmation line", async () => {
    setup(quickAddRoutes());
    dom.getElementById("btn-add-workspace").click();
    dom.getElementById("workspace-name").value = "gamma";
    dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
    dom.getElementById("btn-workspace-save").click();
    await flush(); await flush(); await flush();
    // Guard against over-clearing: the created state's confirmation
    // names the workspace and the resolution, on the form's line.
    expect(formView().hidden).toBeFalsy();
    expect(visibleMessage().textContent).toContain("gamma");
    expect(visibleMessage().textContent)
      .toContain("resolved the data directory and port");
    expect(visibleMessage().hasClass("error")).toBeFalsy();
    // The list's line stays empty while the form screen is up.
    expect(message().textContent).toBe("");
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