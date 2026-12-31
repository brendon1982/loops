"use strict";

// Direct unit tests for the shared anchored-popover positioning
// helper (popover-position.js positionAnchoredPopover): the node
// anchor's below seat and viewport-bottom flip, the above seat and
// its top flip, the point anchor's corner seat with bottom/right edge
// flips (the left clamp at zero included), and the shim-guard no-ops
// (no window, missing rects, zero-width measurement) that leave the
// inline style untouched so the CSS fallback seating stands. The
// chat row flyout's consumption of the helper is covered in
// chat-status-flyout.test.js and chat-status-flyout-cursor.test.js.

const { describe, it, expect, run, FakeElement } = require("./harness.js");
const { loadClientModules } = require("./load.js");

// Boot the modules once (no DOM, no fetch): the helper only needs the
// fake window (the shim-guard seam tests swap it) and the fake
// elements, which this file builds directly.
const ctx = loadClientModules(["dom.js", "popover-position.js"]);
const positionAnchoredPopover = ctx.positionAnchoredPopover;

// A minimal element stand-in: the helper reads getBoundingClientRect
// and writes .style only.
function el(rect) {
  return { style: {}, getBoundingClientRect: () => rect };
}

// The host panel's rect (the viewport origin): a 320x900 sidebar panel.
const HOST = { left: 0, top: 0, width: 320, height: 900 };

describe("popover-position.js: the shared anchored-popover helper", () => {
  // A fake viewport for one test: window.innerWidth/innerHeight set,
  // the shim guards satisfied. Returns the window the helper reads.
  function fakeViewport(width, height) {
    const saved = { w: ctx.window.innerWidth, h: ctx.window.innerHeight };
    ctx.window.innerWidth = width;
    ctx.window.innerHeight = height;
    return () => {
      ctx.window.innerWidth = saved.w;
      ctx.window.innerHeight = saved.h;
    };
  }

  // -- the node anchor: below seat + bottom flip ------------------------------

  it("seats the menu below the node anchor with the gap", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // An anchor at the viewport's top-left: below seat = bottom (44)
      // + gap (4) = 48; 48 + 120 stays inside the 600 viewport.
      const anchor = el({ left: 0, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "below", gap: 4,
      });
      expect(menu.style.top).toBe("48px");
      expect(menu.style.left).toBe(undefined);
    } finally {
      restore();
    }
  });

  it("flips the menu above the anchor when the below seat clips", () => {
    const restore = fakeViewport(400, 400);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // The below seat (644 + 4 + 120 = 768) passes the 400 viewport
      // bottom: the menu flips above the anchor — its bottom sits
      // `gap` above the anchor's top (620 - 120 - 4 = 496).
      const anchor = el({ left: 0, top: 620, width: 320, height: 24,
                          right: 320, bottom: 644 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "below", gap: 4,
      });
      expect(menu.style.top).toBe("496px");
    } finally {
      restore();
    }
  });

  it("seats above the anchor and flips below when the top clips", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Above seat: top (20) - height (120) - gap (4) = -104 < 0, so
      // the below flip lands: bottom (44) + 4 = 48.
      const anchor = el({ left: 0, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "above", gap: 4,
      });
      expect(menu.style.top).toBe("48px");
    } finally {
      restore();
    }
  });

  // -- the "below-left" node anchor: left edge + flip + shift ------------------

  it("seats below-left with the left edge on the anchor", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Below seat + left alignment: top 48, left on the anchor's
      // left (60) — the three-dots flyout idiom.
      const anchor = el({ left: 60, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "below-left", gap: 4,
      });
      expect(menu.style.top).toBe("48px");
      expect(menu.style.left).toBe("60px");
    } finally {
      restore();
    }
  });

  it("below-left flips above when the bottom clips", () => {
    const restore = fakeViewport(400, 400);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // 624 + 4 + 120 passes the 400 bottom: flip above, left stays
      // aligned with the anchor.
      const anchor = el({ left: 60, top: 600, width: 320, height: 24,
                          right: 320, bottom: 624 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "below-left", gap: 4,
      });
      expect(menu.style.top).toBe("476px");
      expect(menu.style.left).toBe("60px");
    } finally {
      restore();
    }
  });

  it("below-left with shift keeps the right edge inside the viewport", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Left 320 + width 140 passes the 400 right edge: shift left so
      // the right edge lands at 400 (left = 260).
      const anchor = el({ left: 320, top: 20, width: 16, height: 24,
                          right: 336, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "below-left", gap: 4, shift: true,
      });
      expect(menu.style.left).toBe("260px");
      expect(menu.style.top).toBe("48px");
    } finally {
      restore();
    }
  });

  it("below-left with shift clamps at the host's left edge", () => {
    const restore = fakeViewport(200, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Left 130 + width 140 passes the 200 right edge, but the
      // right-edge seat (left 60) would cross the host's left edge
      // (100): clamped to the host's left.
      const anchor = el({ left: 130, top: 20, width: 16, height: 24,
                          right: 146, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el({ left: 100, top: 0, width: 320, height: 900 }),
        anchor, side: "below-left", gap: 4, shift: true,
      });
      expect(menu.style.left).toBe("0px");
    } finally {
      restore();
    }
  });

  it("below-left without shift leaves the horizontal placement alone", () => {
    const restore = fakeViewport(200, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Right-edge overflow, but shift is off: only the vertical seat
      // applies (the stylesheet's horizontal placement stands).
      const anchor = el({ left: 30, top: 20, width: 16, height: 24,
                          right: 46, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor, side: "below-left", gap: 4,
      });
      expect(menu.style.top).toBe("48px");
      expect(menu.style.left).toBe("30px");
    } finally {
      restore();
    }
  });

  // -- the host-scroll option: content coordinates ------------------------------

  it("hostScroll adds the host's scroll offsets back", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      const anchor = el({ left: 100, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      const host = el(HOST);
      host.scrollLeft = 20;
      host.scrollTop = 250;
      positionAnchoredPopover(menu, {
        host, anchor, side: "below", gap: 4, hostScroll: true,
      });
      // top = 44 + 4 + scrollTop 250; left is not set by "below".
      expect(menu.style.top).toBe("298px");
      expect(menu.style.left).toBe(undefined);
    } finally {
      restore();
    }
  });

  it("converts viewport coordinates through the host rect", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // A host offset (100, 200) shifts the inline offsets: the below
      // seat (bottom 44 + 4) becomes 48 - 200 = -152.
      const anchor = el({ left: 0, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      positionAnchoredPopover(menu, {
        host: el({ left: 100, top: 200, width: 320, height: 900 }),
        anchor, side: "below", gap: 4,
      });
      expect(menu.style.top).toBe("-152px");
    } finally {
      restore();
    }
  });

  // -- the point anchor: corner seat + edge flips -----------------------------

  it("seats the menu's top-left corner at the point mid-viewport", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Both fits hold (200 + 120 <= 600, 150 + 140 <= 400): no flip,
      // the corner sits exactly at the point.
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor: { x: 150, y: 200 },
        side: "bottom-right",
      });
      expect(menu.style.left).toBe("150px");
      expect(menu.style.top).toBe("200px");
    } finally {
      restore();
    }
  });

  it("flips the point seat upward near the viewport bottom", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // 520 + 120 passes the 600 bottom: the BOTTOM edge goes at the
      // point — top = 520 - 120 = 400.
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor: { x: 100, y: 520 },
      });
      expect(menu.style.top).toBe("400px");
      expect(menu.style.left).toBe("100px");
    } finally {
      restore();
    }
  });

  it("flips the point seat left of the point near the right edge", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // 300 + 140 passes the 400 right edge: the RIGHT edge goes at
      // the point — left = 300 - 140 = 160. No vertical flip applies.
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor: { x: 300, y: 100 },
      });
      expect(menu.style.left).toBe("160px");
      expect(menu.style.top).toBe("100px");
    } finally {
      restore();
    }
  });

  it("clamps the point seat's left edge at zero", () => {
    const restore = fakeViewport(200, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // 100 + 140 passes the 200 right edge, but the right-edge seat
      // would put the left edge at -40: clamped to 0.
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor: { x: 100, y: 100 },
      });
      expect(menu.style.left).toBe("0px");
      expect(menu.style.top).toBe("100px");
    } finally {
      restore();
    }
  });

  it("the top-left point seat never flips", () => {
    const restore = fakeViewport(400, 200);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // Both fits would flip under "bottom-right"; the plain corner
      // seat keeps the corner exactly at the point.
      positionAnchoredPopover(menu, {
        host: el(HOST), anchor: { x: 350, y: 150 }, side: "top-left",
      });
      expect(menu.style.left).toBe("350px");
      expect(menu.style.top).toBe("150px");
    } finally {
      restore();
    }
  });

  // -- the shim guards: no positioning applied --------------------------------

  it("applies nothing when window is undefined", () => {
    const saved = ctx.window;
    // Shadow the global so `typeof window === "undefined"` holds for
    // the helper (the vm context property is deleted, then restored).
    delete ctx.window;
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      const anchor = el({ left: 0, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      positionAnchoredPopover(menu, { host: el(HOST), anchor });
      expect(menu.style.top).toBe(undefined);
      expect(menu.style.left).toBe(undefined);
    } finally {
      ctx.window = saved;
    }
  });

  it("applies nothing when a rect is missing or zero-width", () => {
    const restore = fakeViewport(400, 600);
    try {
      const anchor = el({ left: 0, top: 20, width: 320, height: 24,
                          right: 320, bottom: 44 });
      // The menu's rect method missing entirely: skip.
      const noRect = { style: {} };
      positionAnchoredPopover(noRect, { host: el(HOST), anchor });
      expect(noRect.style.top).toBe(undefined);
      // The menu's rect reports zero width (the test shim): skip.
      const zero = el({ left: 0, top: 0, width: 0, height: 0,
                        right: 0, bottom: 0 });
      positionAnchoredPopover(zero, { host: el(HOST), anchor });
      expect(zero.style.top).toBe(undefined);
      // The host's rect missing: skip.
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      positionAnchoredPopover(menu, { host: { style: {} }, anchor });
      expect(menu.style.top).toBe(undefined);
      // A node anchor with no rect method: skip.
      positionAnchoredPopover(menu, { host: el(HOST),
        anchor: { style: {} } });
      expect(menu.style.top).toBe(undefined);
    } finally {
      restore();
    }
  });

  it("applies nothing when the node anchor is missing", () => {
    const restore = fakeViewport(400, 600);
    try {
      const menu = el({ left: 0, top: 0, width: 140, height: 120,
                        right: 140, bottom: 120 });
      // No anchor at all: a plain no-op.
      positionAnchoredPopover(menu, { host: el(HOST) });
      expect(menu.style.top).toBe(undefined);
      expect(menu.style.left).toBe(undefined);
    } finally {
      restore();
    }
  });

  // -- the integration contract: the shim elements behave ---------------------

  it("FakeElement-shaped menus measure through the same guards", () => {
    // The helper runs against the harness's FakeElement in the real
    // consumers: a detached FakeElement has no rect method until the
    // shim installs one, and the zero-rect guard skips it. Here the
    // guard path is the contract the chat-status tests rely on.
    const restore = fakeViewport(400, 600);
    try {
      const menu = new FakeElement("div");
      menu.style = {};
      // FakeElement has no getBoundingClientRect by default: the
      // helper must skip without throwing.
      positionAnchoredPopover(menu, {
        host: new FakeElement("div"),
        anchor: { x: 10, y: 10 },
      });
      expect(menu.style.top).toBe(undefined);
    } finally {
      restore();
    }
  });
});

run();