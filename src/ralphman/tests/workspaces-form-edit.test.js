"use strict";

// Tests for the control plane's switcher view's edit-mode behavior:
// pre-filled forms, dirty tracking and modified marks, the edit
// submit payloads, edit-mode hints and the supervision-impact context
// line, cancel-with-unsaved-changes confirmation, Escape handling,
// and the form's stylesheet surface.
//
// Split from workspaces-form.test.js by surface area; shared
// boot/fixtures live in workspaces-test-helpers.js. Every test moved
// verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const { STATIC_DIR } = require("./load.js");
const acc = require("./workspaces-test-helpers.js");
const fs = require("fs");
const path = require("path");
const { workspacesFixture, formView, listScreen, rows, confirmStub } = acc;

describe("Workspaces switcher view: edit mode and dirty tracking", () => {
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

it("edit mode marks a field as modified while its example line stays in place", async () => {
  setup();
  await mod.refresh();
  await flush();
  mod.openEditForm(workspacesFixture().workspaces[0]);
  const name = dom.getElementById("workspace-name");
  // The field is a <stylized-field>: the prose hint and the example
  // line are distinct shadow-DOM nodes rendered from the component's
  // hint/example attributes.
  const hint = name.shadowRoot.querySelector(".hint");
  expect(hint).toBeTruthy();
  const example = name.shadowRoot.querySelector(".hint-example");
  expect(example).toBeTruthy();
  expect(example).not.toBe(hint);
  // Marking the field with the modified class (a value differing
  // from the entry's "alpha") does not touch the example line: it
  // keeps its node, class and text. The component toggles `modified`
  // on its HOST as its value drifts from the baseline; the example
  // part is untouched by the marker.
  name.value = "gamma";
  name.control.dispatchEvent({ type: "input" });
  expect(name.hasClass("modified")).toBe(true);
  expect(example.hasClass("hint-example")).toBe(true);
  expect(example.hasClass("modified")).toBe(false);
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
    const field = dom.getElementById(inputId);
    // The field is a <stylized-field>: the hint is the component's
    // shadow-DOM .hint node, rendered from its hint attribute.
    const hint = field.shadowRoot.querySelector(".hint");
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
  // fire events, so dispatch the input event on the field's inner
  // control — the surface the component's own listener sits on).
  port.value = "9001";
  port.control.dispatchEvent({ type: "input" });
  expect(port.hasClass("modified")).toBe(true);
  expect(dist.hasClass("modified")).toBeFalsy();
  // Reverting the value clears the mark again.
  port.value = "8001";
  port.control.dispatchEvent({ type: "input" });
  expect(port.hasClass("modified")).toBeFalsy();
  // Add mode marks fields that differ from the blank baseline: a
  // filled name is modified, the untouched fields are not.
  mod.openAddForm();
  const name = dom.getElementById("workspace-name");
  expect(name.hasClass("modified")).toBeFalsy();
  name.value = "gamma";
  name.control.dispatchEvent({ type: "input" });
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

it("the form carries no chrome overrides of the settings idiom", () => {
  // The JS harness does not load CSS; assert the workspace sheet
  // carries NO override of the settings form idiom: the form renders
  // inside the .settings-scroll region on the shared
  // .settings-form/.settings-section grid, so its own card chrome,
  // reading width, control cap and full-row field rule are all gone
  // (the layout itself is pinned structurally in
  // workspaces-form-layout.test.js). The form element carries only the
  // shared class.
  const css = fs.readFileSync(
    path.join(STATIC_DIR, "css", "workspace.css"), "utf-8");
  expect(css).not.toMatch(/\.workspace-form\s*\{/);
  expect(css).not.toContain(".workspace-form .settings-section");
  expect(css).not.toContain(".workspace-resolved");
  const form = dom.getElementById("workspace-form");
  expect(form.hasClass("settings-form")).toBe(true);
  expect(form.hasClass("workspace-form")).toBe(false);
  // The modified-marker rules live in the <stylized-field> component's
  // sheet (the form's fields are components); stylized-field.test.js
  // asserts those marker rules.
  const fieldCss = fs.readFileSync(
    path.join(STATIC_DIR, "css", "stylized-field.css"), "utf-8");
  expect(fieldCss).toContain("stylized-field.modified::part(control)");
  expect(fieldCss).toContain("stylized-field.modified::part(hint)::after");
});

});

run();
