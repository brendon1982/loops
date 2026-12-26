"use strict";

// Cursor-anchored row flyout tests: the right-click point seat
// (popover-position.js positionAnchoredPopover, the chat row
// flyout's point anchor) — the menu's top-left corner at the cursor
// by default, the bottom edge at the point near the viewport bottom,
// the right edge at the point near the right edge (clamped to >= 0),
// the width-neutralising rule (the placed width never varies with
// the click x), and the row-anchor fallback when the event carries
// no clientX/clientY. The node-anchored (three-dots) seat and its
// viewport-bottom flip are covered in chat-status-flyout.test.js
// and must stay green.

const { describe, it, expect, flush, run, FakeElement } =
  require("./harness.js");
const fs = require("fs");
const path = require("path");
const H = require("./chat-status-test-helpers.js");

describe("Chat status views: the cursor-anchored row flyout", () => {
  // The sidebar panel (the flyout's host: chat-status.js appends the
  // open menu here, positioned relative to it).
  function panel() {
    return H.dom.getElementById("chat-list").parentNode;
  }

  // The row <li> (the right-click surface) inside the item list.
  function row() {
    return panel().querySelector(".item-list").children[0];
  }

  // Close any open flyout (Escape through the document-level
  // listener the status module wired): the width regression opens a
  // fresh menu per click x.
  function closeFlyout() {
    const menu = panel().querySelector(".chat-row-menu");
    if (!menu) return;
    for (const fn of H.dom.listeners.keydown || []) {
      if (fn) fn({ key: "Escape" });
    }
  }

  // Right-click with an explicit cursor point (the shim's events are
  // plain objects, so the coordinates are set by hand; production
  // contextmenu events carry them natively).
  function contextmenuAt(el, x, y) {
    const event = { type: "contextmenu", defaultPrevented: false,
                    clientX: x, clientY: y,
                    preventDefault() { this.defaultPrevented = true; } };
    el.dispatchEvent(event);
    return event;
  }

  // Fake layout for the seat's guards: a 400x600 viewport, the panel
  // at the origin, and a 140x120 menu stand-in seated by its inline
  // left/top (the same shim rect discipline as
  // chat-status-flyout.test.js). Returns a restore function.
  function fakeLayout() {
    const win = H.ctx.window;
    const saved = { w: win.innerWidth, h: win.innerHeight };
    win.innerWidth = 400;
    win.innerHeight = 600;
    const host = panel();
    const savedRect = FakeElement.prototype.getBoundingClientRect;
    FakeElement.prototype.getBoundingClientRect = function () {
      if (this === host) {
        return { left: 0, top: 0, right: 320, bottom: 900,
                 width: 320, height: 900 };
      }
      const left = parseFloat(this.style.left) || 0;
      const top = parseFloat(this.style.top) || 0;
      return { left, top, right: left + 140, bottom: top + 120,
               width: 140, height: 120 };
    };
    return () => {
      FakeElement.prototype.getBoundingClientRect = savedRect;
      win.innerWidth = saved.w;
      win.innerHeight = saved.h;
    };
  }

  it("a cursor point mid-viewport seats the menu's top-left corner there", async () => {
    await H.setup();
    const restore = fakeLayout();
    try {
      contextmenuAt(row(), 150, 200);
      await flush();
      const menu = panel().querySelector(".chat-row-menu");
      expect(menu).toBeTruthy();
      // The point (150, 200), the menu 140x120: both fits hold
      // (200 + 120 <= 600, 150 + 140 <= 400), so no flip — the
      // corner sits exactly at the point.
      expect(menu.style.left).toBe("150px");
      expect(menu.style.top).toBe("200px");
    } finally {
      restore();
    }
  });

  it("a point near the viewport bottom flips the menu upward", async () => {
    await H.setup();
    const restore = fakeLayout();
    try {
      // 520 + 120 (menu height) passes the 600 bottom: the menu's
      // BOTTOM edge goes at the point — top = 520 - 120 = 400.
      contextmenuAt(row(), 100, 520);
      await flush();
      const menu = panel().querySelector(".chat-row-menu");
      expect(menu.style.top).toBe("400px");
      expect(menu.style.left).toBe("100px");
    } finally {
      restore();
    }
  });

  it("a point near the right edge shifts the menu left of it", async () => {
    await H.setup();
    const restore = fakeLayout();
    try {
      // 300 + 140 (menu width) passes the 400 right edge: the menu's
      // RIGHT edge goes at the point — left = 300 - 140 = 160. The
      // point sits high enough vertically that no flip applies.
      contextmenuAt(row(), 300, 100);
      await flush();
      const menu = panel().querySelector(".chat-row-menu");
      expect(menu.style.left).toBe("160px");
      expect(menu.style.top).toBe("100px");
    } finally {
      restore();
    }
  });

  it("the right-edge flip clamps the menu's left edge at zero", async () => {
    await H.setup();
    const restore = fakeLayout();
    const win = H.ctx.window;
    // A 140-wide menu only needs the clamp when the viewport is narrow
    // enough that the right-edge seat would go negative: 200 wide.
    win.innerWidth = 200;
    try {
      // 100 + 140 passes the 200 right edge, but seating the right
      // edge at the point would put the left edge at -40: clamped to
      // 0 (the clamped seat, not the right-edge seat).
      contextmenuAt(row(), 100, 100);
      await flush();
      const menu = panel().querySelector(".chat-row-menu");
      expect(menu.style.left).toBe("0px");
      expect(menu.style.top).toBe("100px");
    } finally {
      restore();
    }
  });

  // -- the width bug: placement width never varies with the click x -----------

  it("the placed width is the natural content width at any click x", async () => {
    // The width bug the flyout carried: .chat-row-menu is absolutely
    // positioned with an inline `left` from the cursor x, and an
    // absolutely-positioned shrink-to-fit box sizes against the
    // available width LEFT of that `left` — so clicking left of the
    // menu stretched the panel to the panel's right edge while
    // clicking near the right edge gave the natural width. The
    // neutraliser is chat.css's explicit `width: max-content` on the
    // menu, asserted structurally in the next test (the fake DOM has
    // no layout engine to measure the shrink-to-fit against).
    // What this behavioral test pins is the placement path itself:
    // every click x opens the menu at its own point seat (the x at
    // the right edge takes the right-edge seat, left = 300 - 140 =
    // 160 — the documented flip), one menu at a time, and the
    // shim-measured rect carries the natural content width (140) at
    // every position — the same width the max-content rule lands in
    // a real browser.
    await H.setup();
    const restore = fakeLayout();
    const widths = [];
    try {
      for (const [x, left] of [[10, 10], [80, 80], [160, 160],
                               [300, 160]]) {
        closeFlyout();
        contextmenuAt(row(), x, 100);
        await flush();
        const menu = panel().querySelector(".chat-row-menu");
        expect(menu).toBeTruthy();
        // The point seat landed where the helper's flip rules put
        // it (host at the origin).
        expect(menu.style.left).toBe(left + "px");
        widths.push(menu.getBoundingClientRect().width);
      }
      expect(Array.from(new Set(widths))).toHaveLength(1);
      // The natural content width the shim's stand-in reports.
      expect(widths[0]).toBe(140);
    } finally {
      restore();
    }
  });

  it("chat.css gives the row menu an explicit max-content width", () => {
    // The CSS half of the fix, asserted structurally (the fake DOM
    // has no layout engine): the rule must carry `width: max-content`
    // so the shrink-to-fit width does not depend on the inline `left`
    // offset (chat.css's comment on the rule explains why).
    const css = fs.readFileSync(
      path.join(path.join(__dirname, "..", "static"), "css",
                "chat.css"), "utf-8");
    const rule = /\.chat-row-menu\s*\{([^}]*)\}/.exec(css);
    expect(rule).toBeTruthy();
    expect(rule[1]).toMatch(/width:\s*max-content/);
  });

  it("a right-click without cursor coordinates falls back to the row anchor", async () => {
    await H.setup();
    // The assertion that matters is "no throw, menu opens, anchored
    // at the row": the plain-object event carries no clientX/
    // clientY, so chat-list.js must pass a null point and openRowMenu
    // must take the node-anchored path. The shim's zero rects skip
    // the seat either way, so no layout is faked here.
    const li = row();
    const event = { type: "contextmenu", defaultPrevented: false,
                    preventDefault() { this.defaultPrevented = true; } };
    li.dispatchEvent(event);
    await flush();
    expect(event.defaultPrevented).toBe(true);
    expect(panel().querySelector(".chat-row-menu")).toBeTruthy();
  });
});

run();