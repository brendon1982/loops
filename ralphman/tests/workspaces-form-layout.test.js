"use strict";

// Structural pins for the workspaces add/edit form screen's layout:
// the same idiom the settings screen uses. The pinned header (title/
// back affordance + the Save/Cancel icon cluster) sits above a
// .settings-scroll region that holds the form and the status line, the
// form is the stock .settings-form of .settings-section grids, and the
// scroll region's data-scrolled marker is synced from its scroll
// position so the top-edge fade only paints once content is scrolled
// above the header.
//
// Modeled on settings-view-layout.test.js; boots the control plane
// through workspaces-test-helpers.js like the other workspaces files.

const { describe, it, expect, run } = require("./harness.js");
const acc = require("./workspaces-test-helpers.js");

describe("Workspaces form screen layout", () => {
  let setup = acc.setup;
  let dom = acc.dom, mod = acc.mod;
  const _setup = setup;
  setup = (options) => {
    const m = _setup(options);
    dom = acc.dom; mod = acc.mod;
    return m;
  };

  // The form screen's panel: located through the view, so another
  // view's panel can never be picked up by accident.
  function formPanel() {
    const view = dom.getElementById("workspace-form-view");
    return view.querySelector(".panel");
  }

  it("pins the header outside the scroll region, form inside it", () => {
    setup();
    mod.openAddForm();
    const panel = formPanel();
    const header = panel.querySelector(".panel-header");
    expect(header).toBeTruthy();
    // The scroll region is a sibling of the header inside the panel,
    // and comes after it: the header stays pinned above the scrolling
    // content.
    const scroll = panel.querySelector(".settings-scroll");
    expect(scroll).toBeTruthy();
    expect(scroll.parentNode).toBe(panel);
    expect([...panel.children].indexOf(header)
      < [...panel.children].indexOf(scroll)).toBe(true);
    // The form and the status line scroll with the region.
    expect(scroll.getElementById("workspace-form")).toBeTruthy();
    expect(scroll.getElementById("workspace-form-message")).toBeTruthy();
    // The actions are pinned in the header, not scrolling with it.
    expect(scroll.getElementById("btn-workspace-save")).toBeFalsy();
    expect(scroll.getElementById("btn-workspace-cancel")).toBeFalsy();
    expect(header.getElementById("btn-workspace-save")).toBeTruthy();
    expect(header.getElementById("btn-workspace-cancel")).toBeTruthy();
    // The back affordance stays in the header too.
    expect(header.getElementById("btn-workspace-back")).toBeTruthy();
  });

  it("the header cluster holds only the save and cancel buttons", () => {
    setup();
    mod.openAddForm();
    const cluster = dom.getElementById("workspace-form-controls");
    expect(cluster).toBeTruthy();
    expect(cluster.hasClass("btn-cluster")).toBeTruthy();
    const buttons = [...cluster.children]
      .filter((c) => c.tagName === "BUTTON");
    expect(buttons).toHaveLength(2);
    expect(buttons[0].attributes.id).toBe("btn-workspace-save");
    expect(buttons[1].attributes.id).toBe("btn-workspace-cancel");
    // Cancel keeps the danger treatment.
    expect(buttons[1].hasClass("danger")).toBe(true);
  });

  it("the save button names the form it submits", () => {
    // The cluster sits OUTSIDE the form element in the pinned header,
    // so the submit button must carry form="workspace-form": without
    // it the button belongs to no form and its click submits nothing
    // (a real silent failure the old text-button-inside-the-form
    // layout masked).
    setup();
    mod.openAddForm();
    const save = dom.getElementById("btn-workspace-save");
    expect(save.getAttribute("type")).toBe("submit");
    expect(save.getAttribute("form")).toBe("workspace-form");
    // The form attribute must name a real form on the page.
    expect(dom.getElementById(save.getAttribute("form"))).toBeTruthy();
  });

  it("the form is the stock settings form of settings-section grids", () => {
    setup();
    mod.openAddForm();
    const form = dom.getElementById("workspace-form");
    expect(form.hasClass("settings-form")).toBe(true);
    // Every section is a grid of fields on the shared .settings-section
    // class (forms.css); no workspaces-specific section styling.
    const sections = [...form.children]
      .filter((child) => child.hasClass("settings-section"));
    expect(sections.length > 0).toBe(true);
    for (const section of sections) {
      expect(section.hasClass("settings-section")).toBe(true);
    }
    // The fields are the shared component, so the stock grid and the
    // 16rem control cap apply to them like on the settings screen.
    for (const id of ["workspace-name", "workspace-directory",
                      "workspace-data-dir", "workspace-port"]) {
      expect(dom.getElementById(id).tagName).toBe("STYLIZED-FIELD");
    }
  });

  it("every settings-section carries a heading", () => {
    // Each section grid is introduced by its h3 (the settings idiom):
    // Identity, Advanced locations (the optional worktree/dist fields),
    // Storage and Server. A heading-less section reads as stray fields.
    setup();
    mod.openAddForm();
    // Advanced mode: the worktree/dist section is revealed, so all
    // four sections are on the form at once.
    mod.setAddMode("full");
    const form = dom.getElementById("workspace-form");
    // querySelectorAll, not form.children: the Storage and Server
    // sections are nested inside the #workspace-full-controls wrapper.
    const sections = [...form.querySelectorAll(".settings-section")];
    expect(sections.length).toBe(4);
    const headings = sections.map((section) => {
      const h3 = section.querySelector("h3");
      expect(h3).toBeTruthy();
      return h3.textContent;
    });
    expect(headings).toEqual(
      ["Identity", "Advanced locations", "Storage", "Server"]);
  });

  it("marks the scroll region as scrolled from its scroll position", () => {
    // The top-edge fade (css/forms.css) only paints in the scrolled
    // state: workspaces.js syncs data-scrolled on the form's scroll
    // region from scrollTop (initial sync + scroll events), exactly as
    // settings.js does for the settings screen.
    setup();
    mod.openAddForm();
    const scroll = formPanel().querySelector(".settings-scroll");
    expect(scroll.dataset.scrolled).toBe("false");
    scroll.scrollTop = 300;
    scroll.dispatchEvent({ type: "scroll" });
    expect(scroll.dataset.scrolled).toBe("true");
    scroll.scrollTop = 0;
    scroll.dispatchEvent({ type: "scroll" });
    expect(scroll.dataset.scrolled).toBe("false");
  });

  it("has no post-create result block in the form markup", () => {
    // The quick-add "created" state is gone: a successful create closes
    // the form and lands on the list (workspaces-form-quick-add.test.js
    // covers the outcome), so no resolved-values block survives.
    setup();
    mod.openAddForm();
    expect(dom.getElementById("workspace-resolved")).toBeFalsy();
    expect(acc.CONTROL_HTML).not.toContain("workspace-resolved");
  });

});

run();
