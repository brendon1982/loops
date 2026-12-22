"use strict";

// Tests for the switcher list's row chrome: the shared
// interactable-card class treatment (card-row + interact-card), the
// cursor opt-out on stopped rows, the grouped action cluster with its
// danger styling, the workspace.css link assertion, and the
// icon-only-button conventions.
//
// Split from workspaces-list.test.js by surface area; shared
// boot/fixtures live in workspaces-test-helpers.js. Every test moved
// verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");
const { rows } = acc;
const CONTROL_HTML = acc.CONTROL_HTML;

describe("Workspaces switcher view: row chrome", () => {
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

it("the action cluster holds the grouped actions and keeps the danger styling",
  async () => {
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