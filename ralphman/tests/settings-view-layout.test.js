"use strict";

// Structural pins for the Settings view's page layout: the pinned
// header (heading + save/reset, no apply note) above a scrolling
// region that holds the form and the status line. The pinned-header
// and no-apply-note tests were moved here from settings-render.test.js
// (page-layout surface, its own cohesion area); assertions are
// identical, every one preserved here. Shared boot/fixtures live in
// settings-test-helpers.js.

const { describe, it, expect, afterEach, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, INDEX_HTML } = helpers;

describe("Settings view layout", () => {
  let dom;
  afterEach(afterEachHook);

  function boot() {
    dom = setup().dom;
  }

  it("pins the header outside the scroll region, form inside it", () => {
    boot();
    const scroll = dom.querySelector(".settings-scroll");
    expect(scroll).toBeTruthy();
    // The scroll wrapper sits inside the panel, as a sibling of the
    // panel header (heading + save/reset stay fixed above it). The
    // header is located via the settings view, not the document: many
    // views carry a .panel-header.
    const panel = scroll.parentNode;
    expect(panel.hasClass("panel")).toBe(true);
    const view = dom.getElementById("settings-view");
    const header = view.querySelector(".panel-header");
    expect(header).toBeTruthy();
    expect(header.parentNode === panel).toBe(true);
    expect([...panel.children].indexOf(header)
      < [...panel.children].indexOf(scroll)).toBe(true);
    // The form and the status line scroll; the header does not.
    expect(scroll.getElementById("settings-form")).toBeTruthy();
    expect(scroll.getElementById("settings-message")).toBeTruthy();
    expect(scroll.getElementById("btn-save-settings")).toBeFalsy();
    expect(scroll.getElementById("btn-reset-settings")).toBeFalsy();
  });

  it("the header cluster holds only the save and reset buttons", () => {
    boot();
    const cluster = dom.getElementById("settings-controls");
    expect(cluster).toBeTruthy();
    expect(cluster.hasClass("btn-cluster")).toBe(true);
    const buttons = Array.from(cluster.children)
      .filter((c) => c.tagName === "BUTTON");
    expect(buttons).toHaveLength(2);
    expect(buttons[0].attributes.id).toBe("btn-save-settings");
    expect(buttons[1].attributes.id).toBe("btn-reset-settings");
  });

  it("marks the scroll region as scrolled from its scroll position", () => {
    // The top-edge fade (css/forms.css) only paints in the scrolled
    // state: settings.js syncs data-scrolled on the scroll region from
    // scrollTop (initial sync + scroll events).
    boot();
    const scroll = dom.querySelector(".settings-scroll");
    expect(scroll.dataset.scrolled).toBe("false");
    scroll.scrollTop = 300;
    scroll.dispatchEvent({ type: "scroll" });
    expect(scroll.dataset.scrolled).toBe("true");
    scroll.scrollTop = 0;
    scroll.dispatchEvent({ type: "scroll" });
    expect(scroll.dataset.scrolled).toBe("false");
  });

  it("has no apply-note in the assembled settings view", () => {
    // The "Changes apply to the next loop" note is gone: save outcome
    // surfaces as a toast (settings.js), and the header stays clean.
    boot();
    expect(dom.getElementById("settings-apply-note")).toBeFalsy();
    expect(INDEX_HTML).not.toContain("settings-apply-note");
  });
});

run();