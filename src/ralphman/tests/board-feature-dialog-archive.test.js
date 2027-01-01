"use strict";

// Tests for the board feature dialog's Archive action: the cluster
// placement (immediately left of Close), the archive-box icon paint,
// the click's archive + close behavior, and the in-flight visibility
// rule. Split from board-feature-dialog.test.js by area; the shared
// helpers live in board-feature-dialog-test-helpers.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const helpers = require("./board-feature-dialog-test-helpers.js");
const { feature, FEATURES, FEATURE_HISTORY, SYSTEM_RUNNING, calls,
  featureDiv } = helpers;

// Per-boot handles; setup() captures them (the same capture pattern as
// board-feature-dialog.test.js).
let dom, ctx, board, confirmDialog, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    helpers.setup(routes));
}

describe("feature dialog archive", () => {
  it("the archive button sits immediately left of the close button, icon painted", () => {
    setup();
    const cluster = dom.getElementById("feature-dialog-cluster");
    const archive = dom.getElementById("btn-feature-archive");
    const close = dom.getElementById("btn-feature-close");
    expect(archive).toBeTruthy();
    // DOM order: the archive button is the close button's immediate
    // previous sibling (pinned to the row's right edge, so "immediately
    // left" is DOM adjacency here).
    expect(archive.parentNode).toBe(cluster);
    const order = Array.from(cluster.children);
    expect(order.indexOf(archive)).not.toBe(-1);
    expect(order.indexOf(close)).toBe(order.indexOf(archive) + 1);
    // Icon-only chrome: title + aria-label live in the partial, the
    // archive-box glyph is painted by the shared icon table.
    expect(archive.hasClass("icon-only")).toBe(true);
    expect(archive.title).toBe("Archive this feature");
    expect(archive.attributes["aria-label"]).toBe("Archive this feature");
    expect(archive.querySelector("svg")).toBeTruthy();
    // The painted markup references the archive-box sprite symbol.
    expect(archive.innerHTML).toContain("archive-box");
  });

  it("clicking the feature dialog's Archive button archives the feature and closes the dialog", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "POST", url: "/api/board/features/f1/archive",
        body: { id: "f1", archived: true } },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const archive = dom.getElementById("btn-feature-archive");
    // A draft feature is archivable: the button shows.
    expect(archive.hidden).toBeFalsy();
    archive.click();
    await flush();
    expect(calls("POST", "/api/board/features/f1/archive")).toHaveLength(1);
    // The dialog closed and the selection dropped.
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
    expect(board.state.selectedFeature).toBeNull();
    // The optimistic local drop took it out of the live columns.
    expect(featureDiv("draft", "f1")).toBeFalsy();
  });

  it("the feature dialog's Archive button hides while the feature's loop is in flight", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f2", body: FEATURES.features[1] },
      { method: "GET", url: "/api/board/features/f2/history",
        body: { history: [] } },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    await board.refreshSystem();
    await board.refresh();
    await board.openFeature("f2");
    // The server 409s an archive while the loop is in flight, so the
    // button is hidden (the same in-flight half of the rule Stop runs).
    expect(dom.getElementById("btn-feature-archive").hidden).toBe(true);
    // A non-running feature shows it.
    await board.openFeature("f1");
    expect(dom.getElementById("btn-feature-archive").hidden).toBeFalsy();
  });

  it("the feature dialog's Archive button hides for an already-archived feature", async () => {
    // An archived feature is reachable only through the archive view
    // (GET /api/board/features filters archived rows out), so its
    // route is bespoke here.
    const archived = feature("f6", "archived", "Archived feature", 6);
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f6", body: archived },
      { method: "GET", url: "/api/board/features/f6/history",
        body: { history: [] } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    await board.refresh();
    await board.openFeature("f6");
    // There is nothing left to archive: the button is hidden. Unarchive
    // lives in the archive view's card flyout, not this dialog.
    expect(dom.getElementById("btn-feature-archive").hidden).toBe(true);
    // The dialog still opens on the archived feature (title rendered).
    expect(dom.getElementById("feature-dialog").hidden).toBeFalsy();
    expect(dom.getElementById("feature-dialog-title").textContent)
      .toBe("Archived feature");
  });

  it("the ask-agent and Edit buttons hide for an archived feature, show otherwise", async () => {
    const archived = feature("f6", "archived", "Archived feature", 6);
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f6", body: archived },
      { method: "GET", url: "/api/board/features/f6/history",
        body: { history: [] } },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    await board.refresh();
    // An archived feature is out of the way: the archive view's card
    // flyout owns its actions, so the dialog's mutating affordances
    // (ask-agent, Edit, Archive) are all hidden.
    await board.openFeature("f6");
    expect(dom.getElementById("btn-feature-ask-agent").hidden).toBe(true);
    expect(dom.getElementById("btn-feature-edit").hidden).toBe(true);
    expect(dom.getElementById("btn-feature-archive").hidden).toBe(true);
    // Every non-archived status keeps both buttons exactly as before:
    // a draft (not in flight) shows them.
    await board.openFeature("f1");
    expect(dom.getElementById("btn-feature-ask-agent").hidden).toBeFalsy();
    expect(dom.getElementById("btn-feature-edit").hidden).toBeFalsy();
    // The Stop button keeps its in-flight rule: a non-running feature
    // does not show it, and archiving does not change that.
    expect(dom.getElementById("btn-feature-stop").hidden).toBe(true);
  });

  it("an archived feature never shows the edit form", async () => {
    // The archived-render guard (an edit form left open when the
    // dialog re-renders onto an archived feature must close) is not
    // reachable through the public surface — open() resets the editing
    // flag — so the dialog module is driven directly with a live
    // editing flag: the archived render must hide the form, hide the
    // mutating affordances, and drop the popover registry entry
    // through the existing close path.
    const archived = feature("f6", "archived", "Archived feature", 6);
    const draft = feature("f6", "draft", "Draft feature", 6);
    let closedCalls = 0;
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f6/history",
        body: { history: [] } },
    ]);
    const dialog = ctx.createFeatureDialogModule({
      api: ctx.api,
      el: {
        featureDialog: dom.getElementById("feature-dialog"),
        featureDialogTitle: dom.getElementById("feature-dialog-title"),
        featureEditForm: dom.getElementById("feature-edit-form"),
        featureEditTitle: dom.getElementById("feature-edit-title"),
        featureEditDescription:
          dom.getElementById("feature-edit-description"),
        featureDescription: dom.getElementById("feature-description"),
        featureGoals: dom.getElementById("feature-goals"),
        featureHistory: dom.getElementById("feature-history"),
        featureTabGoals: dom.getElementById("feature-tab-goals"),
        featureTabHistory: dom.getElementById("feature-tab-history"),
        btnFeatureAskAgent: dom.getElementById("btn-feature-ask-agent"),
        btnFeatureEdit: dom.getElementById("btn-feature-edit"),
        btnFeatureStop: dom.getElementById("btn-feature-stop"),
        btnFeatureArchive: dom.getElementById("btn-feature-archive"),
        btnFeatureClose: dom.getElementById("btn-feature-close"),
        btnSaveFeature: dom.getElementById("btn-feature-save"),
      },
      onEditClosed: () => { closedCalls++; },
      shared: {
        getSelectedFeature: () => "f6",
        setSelectedFeature: () => {},
        getSystem: () => ({ running: false }),
        findFeature: () => draft,
        attachStreams: () => {},
        refresh: async () => {},
      },
    });
    // Wire the instance's own buttons (the booted board's listeners
    // are inert here: its selection is null), open the form on a
    // draft render, then re-render onto the archived feature.
    dialog.wire();
    dialog.render(draft);
    dom.getElementById("btn-feature-edit").click();
    expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
    // The editing flag is alive: the Edit button flipped to Cancel.
    expect(dom.getElementById("btn-feature-edit").title)
      .toBe("Cancel editing this feature");
    // The re-render onto the archived feature closes the form, hides
    // the mutating affordances, and drops the registry entry exactly
    // once through the dialog's close path.
    dialog.render(archived);
    expect(dom.getElementById("feature-edit-form").hidden).toBe(true);
    expect(dom.getElementById("btn-feature-edit").hidden).toBe(true);
    expect(dom.getElementById("btn-feature-ask-agent").hidden).toBe(true);
    expect(closedCalls).toBe(1);
    // The edit flag is reset: the Edit button's label is back to its
    // non-editing state (no stale "Cancel").
    expect(dom.getElementById("btn-feature-edit").title)
      .toBe("Edit this feature");
  });
});

run();
