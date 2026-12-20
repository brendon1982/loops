"use strict";

// Tests for the control plane's switcher view's row navigation: a
// running entry's card and header clicks navigate to its UI, a
// button click on a row does not double-navigate, and a stopped
// row's card is inert.
//
// Split from workspaces-form.test.js by surface area; shared
// boot/fixtures live in workspaces-test-helpers.js. Every test moved
// verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");
const { rows, formView } = acc;

describe("Workspaces switcher view: row navigation", () => {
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

});

run();
