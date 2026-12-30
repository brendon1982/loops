"use strict";

// Shared fixtures and boot helper for the workspaces view test files
// (workspaces-list, workspaces-form). Extracted from the former
// monolithic workspaces.test.js so every split file boots the control
// plane the same way; the fixtures are identical to the originals.
//
// Per-boot shared state lives in `state`; setup() fills it and the
// getters below expose it to the caller. Each test file runs in its
// own child process (run-all.js), so module-level state is per-file
// safe.

const { describe, expect, buildDom, installFetch, afterEach } =
  require("./harness.js");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { loadClientModules, STATIC_JS,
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

// The default fetch mock: the two-entry list, w1 running, w2 stopped.
// Individual tests may replace specific routes before setup.
// The control plane's script set, mirrored from control_foot.html.
// tool-bubble.js rides along: the shared exports block references its
// ToolBubbleElement unconditionally, and customElements.define is
// harmless without a <tool-bubble> element in the page. toast.js rides
// along for the same reason: the shared exports block references the
// toast function unconditionally, and the control page mounts a
// <toast-host> tag that upgrades only when the class is registered.
const CONTROL_SCRIPTS = ["api.js", "dom.js", "stylized-field.js", "icons.js", "format.js",
  "registry.js", "tool-bubble.js", "confirm.js", "toast.js", "nav.js",
  "workspaces-form-validation.js", "workspaces-form.js", "workspaces.js",
  "app-boot-views.js"];

function setup(options) {
  const opts = options || {};
  // Boot order matters for the custom-element classes: the modules
  // load FIRST so the shared registry holds the real classes, then
  // buildDom upgrades the markup's custom elements (constructing them
  // while the context's document global is still null — <stylized-field>
  // defers its build, see stylized-field.js). The fake document is
  // installed afterwards, and a configure pass completes every
  // deferred field build now that its attributes and the document
  // are both available.
  state.ctx = loadClientModules(CONTROL_SCRIPTS);
  state.toastTimers = makeToastTimerShim();
  // Install the toast timer shim BEFORE buildDom so the <toast-host>
  // upgrade picks it up; the hook is resolved per toast anyway, so the
  // ordering is safe either way (chat-test-helpers.js pattern).
  state.ctx.window._toastScheduler = state.toastTimers.schedule;
  state.ctx.window._toastCanceller = state.toastTimers.cancel;
  state.dom = buildDom(CONTROL_HTML);
  state.ctx.document = state.dom;
  for (const field of state.dom.querySelectorAll("stylized-field")) {
    field.configure();
  }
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
  state.fetchMock = installFetch(routes);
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
  const entry = state.ctx.getViewRegistry()
    .find((e) => e.name === "workspaces");
  expect(entry).toBeTruthy();
  const realFactory = entry.factory;
  let bootedModule = null;
  entry.factory = function (factoryDeps) {
    state.deps = factoryDeps;
    state.deps.confirm = opts.confirm
      || ((text) => { confirmCalls.push(text); return Promise.resolve(true); });
    bootedModule = realFactory(factoryDeps);
    return bootedModule;
  };
  const controlMain = fs.readFileSync(
    path.join(STATIC_JS, "control_main.js"), "utf-8");
  vm.runInContext(controlMain, state.ctx, { filename: "control_main.js" });
  expect(state.deps).toBeTruthy();
  expect(bootedModule).toBeTruthy();
  // The module under test is the instance the bootstrap constructed.
  state.mod = bootedModule;
  // The form's submit handler only fires through a real form-submit
  // event (a button click alone does not dispatch one, even in a
  // browser); wire the test save button to dispatch it, mirroring
  // native form semantics.
  state.dom.getElementById("btn-workspace-save")
    .addEventListener("click", (event) => {
      if (event.preventDefault) event.preventDefault();
      state.dom.getElementById("workspace-form")
        .dispatchEvent({ type: "submit", preventDefault() {} });
    });
  return state.mod;
}

// A queue-based toast timer shim: schedule() records a closure,
// fire() drains it (like a timer elapsing) — the toast.test.js /
// chat-test-helpers.js pattern. Installed per boot BEFORE buildDom so
// no toast ever waits on a real timer.
function makeToastTimerShim() {
  const queue = [];
  return {
    schedule(fn) { queue.push(fn); },
    cancel(fn) {
      const i = queue.indexOf(fn);
      if (i !== -1) queue.splice(i, 1);
    },
    fire() {
      const batch = queue.splice(0);
      for (const fn of batch) fn();
    },
    pending() { return queue.length; },
  };
}

// Per-boot shared state: setup() fills these in; the getters below
// expose them to the caller. Each test file runs in its own child
// process (run-all.js), so module-level state is per-file safe.
const state = {};

// The confirm dialogue's answer, recorded by the deps' confirm fn.
// setup() wires opts.confirm into the deps it captures; a test that
// declares confirmStub passes its fn as opts.confirm.
let confirmCalls = [];

// The rendered <li> rows, skipping the empty placeholder <li>.
function rows() {
  return [...state.dom.getElementById("workspaces-list").children]
    .filter((li) => !li.hasClass("empty"));
}

function placeholder() {
  return [...state.dom.getElementById("workspaces-list").children]
    .find((li) => li.hasClass("empty")) || null;
}

function button(row, cls) {
  return row.querySelector("." + cls) ||
    [...row.querySelectorAll("button")].find((b) => b.hasClass(cls));
}

function message() {
  return state.dom.getElementById("workspaces-message");
}

// The message span of the screen currently visible: the form screen
// carries its own header message area, so messages set while the
// form is open surface there instead.
function visibleMessage() {
  const formView = state.dom.getElementById("workspace-form-view");
  return formView && !formView.hidden
    ? state.dom.getElementById("workspace-form-message") : message();
}

// The list screen container: hidden while the form screen is up.
function listScreen() {
  return state.dom.getElementById("workspaces-list-screen");
}

function formView() {
  return state.dom.getElementById("workspace-form-view");
}

function confirmStub(answer) {
  const stub = {
    calls: [],
    // The options object of the most recent ask() (null until one is
    // asked), so a test can assert the confirm button label too.
    options: null,
    fn: (text, options) => { stub.calls.push(text); stub.options = options;
      return Promise.resolve(answer); },
  };
  return stub;
}

// Restore the real fetch after every test, matching the original
// file's afterEach; the split modules register it via this suite.
describe("Workspaces switcher view (shared setup)", () => {
  afterEach(() => { if (state.fetchMock) state.fetchMock.restore(); });
});

module.exports = {
  workspacesFixture,
  statusFixture,
  CONTROL_HTML,
  setup,
  rows,
  placeholder,
  button,
  message,
  visibleMessage,
  listScreen,
  formView,
  confirmStub,
  get dom() { return state.dom; },
  get ctx() { return state.ctx; },
  get mod() { return state.mod; },
  get fetchMock() { return state.fetchMock; },
  get deps() { return state.deps; },
  get toastTimers() { return state.toastTimers; },
  // The toast cards in the host's shadow stack (oldest first) and
  // their texts — the assertion surface for migrated outcome messages.
  get toastCards() {
    const host = state.dom && state.dom.querySelector("toast-host");
    return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
  },
  get toastTexts() {
    return Array.prototype.map.call(module.exports.toastCards, (card) =>
      card.querySelector(".toast-text").textContent);
  },
};
