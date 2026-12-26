"use strict";

// The feature dialog's inline edit form's popover anchoring
// (board-helpers.js anchorEditFormToHeader through the shared
// positioning helper, popover-position.js): the below-Edit-button
// seat and the near-viewport-bottom flip. Split from
// board-feature-dialog.test.js (the dialog's general behavior);
// shared fixtures live in board-fixtures.js. The goal dialog's
// equivalent coverage lives in board-goal-edit.test.js.

const { describe, it, expect, run, FakeElement } =
  require("./harness.js");
const { FEATURES, bootBoard } = require("./board-fixtures.js");

let dom, ctx, board;

function setup() {
  ({ dom, ctx, board } = bootBoard([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1",
      body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: [] } },
  ]));
}

// A getBoundingClientRect stand-in for the edit form: a fixed 360x300
// box at the form's inline left/top (the form's stylesheet sizes are
// width: 360px; the height stands in for a populated form). Any other
// element reports no rect — the helper's no-layout skip.
function formRectShim() {
  FakeElement.prototype.getBoundingClientRect = function () {
    if (this !== dom.getElementById("feature-edit-form"))
      return undefined;
    const left = parseFloat(this.style.left) || 0;
    const top = parseFloat(this.style.top) || 0;
    return { left, top, width: 360, height: 300,
             right: left + 360, bottom: top + 300 };
  };
}

describe("feature dialog: edit form popover anchoring", () => {
  it("clicking Edit seats the feature edit form below the Edit button", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    // The shim DOM has no layout engine; fake measured rects and a
    // viewport so the shared positioning helper computes the form's
    // inline offsets. The overlay spans the whole viewport while the
    // inner .board-dialog (the form's positioned ancestor) does not,
    // so the two rects differ: the helper must measure the INNER
    // dialog, matching the ancestor that resolves the inline `top`.
    const win = ctx.window;
    const savedH = win.innerHeight;
    win.innerHeight = 900;
    dom.getElementById("feature-dialog").getBoundingClientRect =
      () => ({ left: 0, top: 0, right: 1200, bottom: 900 });
    const dialogPanel = dom.getElementById("feature-dialog")
      .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
    dialogPanel.getBoundingClientRect =
      () => ({ left: 100, top: 200, right: 720, bottom: 700 });
    dom.getElementById("btn-feature-edit").getBoundingClientRect =
      () => ({ left: 400, top: 210, right: 450, bottom: 238 });
    const savedRect = FakeElement.prototype.getBoundingClientRect;
    formRectShim();
    try {
      dom.getElementById("btn-feature-edit").click();
      expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
      // Hanging against the button, with the same anchoring
      // convention as the ask-agent menu: the top edge sits 4px below
      // the button's bottom edge (button bottom 238 - host top 200 +
      // 4 = 42) and the left edge aligns with the button's left edge
      // (button left 400 - host left 100 = 300), both resolved against
      // the inner dialog's rect. Measuring the viewport-spanning
      // overlay instead would seat the form far below the dialog or
      // detached at the left edge.
      expect(dom.getElementById("feature-edit-form").style.top).toBe("42px");
      expect(dom.getElementById("feature-edit-form").style.left).toBe("300px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = savedRect;
      win.innerHeight = savedH;
    }
  });

  it("a tall feature edit form near the viewport bottom flips above the Edit button", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    // A low button in a short viewport: the below seat (button bottom
    // 660 + 4 + form height 300 = 964) clips the 700 bottom, so the
    // shared helper flips the form above the button — its bottom edge
    // lands 4px over the button's top edge (600 - 300 - 4 = 296).
    const win = ctx.window;
    const savedH = win.innerHeight;
    win.innerHeight = 700;
    const dialogPanel = dom.getElementById("feature-dialog")
      .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
    dialogPanel.getBoundingClientRect =
      () => ({ left: 100, top: 200, right: 720, bottom: 700 });
    dom.getElementById("btn-feature-edit").getBoundingClientRect =
      () => ({ left: 400, top: 600, right: 450, bottom: 660 });
    const savedRect = FakeElement.prototype.getBoundingClientRect;
    formRectShim();
    try {
      dom.getElementById("btn-feature-edit").click();
      expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
      // Viewport 296 - host top 200 = 96 host-relative.
      expect(dom.getElementById("feature-edit-form").style.top).toBe("96px");
      expect(dom.getElementById("feature-edit-form").style.left).toBe("300px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = savedRect;
      win.innerHeight = savedH;
    }
  });
});

run();
