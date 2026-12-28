"use strict";

// Tests for the workspaces add form's validation failure surfaces:
// the three-channel answer (error toast, per-field error state +
// scroll/focus, status line), the re-submit clearing of the previous
// offender's mark, and the no-error-after-success invariant. Split
// from workspaces-form.test.js by surface area; shared boot/fixtures
// live in workspaces-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");
const { workspacesFixture, visibleMessage } = acc;

describe("Workspaces switcher view: add form validation failure surfaces", () => {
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

// Every tracked field's <stylized-field> host, by FORM_FIELDS key.
function fieldHosts() {
  const ids = { name: "workspace-name",
    workspaceDirectory: "workspace-directory",
    dataDir: "workspace-data-dir",
    worktreeRoot: "workspace-worktree-root",
    distDir: "workspace-dist-dir",
    launchCommand: "workspace-launch-command",
    port: "workspace-port" };
  const hosts = {};
  for (const [key, id] of Object.entries(ids)) {
    hosts[key] = dom.getElementById(id);
  }
  return hosts;
}

it("a validation failure toasts the message and marks the offending field", async () => {
  setup();
  await flush();
  // Advanced mode: quick add skips most rules.
  mod.openAddForm();
  dom.getElementById("btn-add-mode-full").click();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("workspace-data-dir").value = "C:\\data\\gamma";
  dom.getElementById("workspace-port").value = "abc";
  dom.getElementById("btn-workspace-save").click();
  await flush();
  // Channel 1: the error toast carries the problem message.
  expect(acc.toastTexts).toEqual(["Port must be an integer."]);
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
  // Channel 2: the offending field is in its error state with the
  // message, and its inner control is focused.
  const port = fieldHosts().port;
  expect(port.error).toBe("Port must be an integer.");
  expect(port.hasClass("invalid")).toBeTruthy();
  expect(port.control.focused).toBeTruthy();
  // The other fields stay clean.
  for (const [key, host] of Object.entries(fieldHosts())) {
    if (key !== "port") expect(host.error).toBe("");
  }
  // Channel 3: the status line still carries the message.
  expect(visibleMessage().textContent).toContain("Port must be an integer.");
});

it("a re-submit clears the previous field's error and marks the new offender", async () => {
  setup();
  await flush();
  mod.openAddForm();
  dom.getElementById("btn-add-mode-full").click();
  dom.getElementById("btn-workspace-save").click();
  await flush();
  const hosts = fieldHosts();
  expect(hosts.name.error).toContain("Name");
  // Fix the name, break a different field: only the new offender is
  // marked.
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "relative/dir";
  dom.getElementById("btn-workspace-save").click();
  await flush();
  expect(hosts.name.error).toBe("");
  expect(hosts.name.hasClass("invalid")).toBeFalsy();
  expect(hosts.workspaceDirectory.error)
    .toContain("must be an absolute path");
  expect(hosts.workspaceDirectory.control.focused).toBeTruthy();
});

it("a successful submit leaves no field in an error state", async () => {
  setup({ extraRoutes: [
    { method: "POST", url: "/api/workspaces", status: 201,
      body: Object.assign({}, workspacesFixture().workspaces[0],
        { id: "w3", name: "gamma", port: 8003 }) },
  ] });
  await flush();
  mod.openAddForm();
  dom.getElementById("btn-add-mode-full").click();
  dom.getElementById("workspace-name").value = "gamma";
  dom.getElementById("workspace-directory").value = "C:\\ws\\gamma";
  dom.getElementById("workspace-data-dir").value = "C:\\data\\gamma";
  dom.getElementById("workspace-port").value = "8003";
  // A first failing submit marks the port, then a valid submit must
  // clear every mark.
  dom.getElementById("workspace-port").value = "abc";
  dom.getElementById("btn-workspace-save").click();
  await flush();
  expect(fieldHosts().port.error).toBe("Port must be an integer.");
  dom.getElementById("workspace-port").value = "8003";
  dom.getElementById("btn-workspace-save").click();
  await flush(); await flush(); await flush();
  for (const host of Object.values(fieldHosts())) {
    expect(host.error).toBe("");
    expect(host.hasClass("invalid")).toBeFalsy();
  }
  // The failure toast, then the create's success confirmation: the
  // marks and the failure are gone, the outcome is the toast.
  expect(acc.toastTexts).toEqual(["Port must be an integer.",
    'Workspace "gamma" added.']);
  expect(acc.toastCards[1].hasClass("success")).toBe(true);
});
});

run();
