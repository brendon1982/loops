"use strict";

// Tests for the per-message overflow affordance and its menu
// (static/js/chat-messages.js buildDotsAffordance +
// static/js/chat-message-menu.js): the dots icon on every bubble
// shape, the menu's open/dismissal, and its seating (viewport-edge
// shift, content coordinates while scrolled, flip near the viewport
// bottom). Split by area from the former monolithic file: the
// right-click path and branch flow live in the sibling split file
// chat-message-menu-contextmenu.test.js; both share the fixtures and
// helpers in chat-message-menu-test-helpers.js.

const { describe, it, expect, run, FakeElement } =
  require("./harness.js");
const H = require("./chat-message-menu-test-helpers.js");

describe("Chat message overflow menu: dots affordance + seating", () => {
  const acc = H.acc;
  const { openShapes, messageDivs, dotsOf, openMenu, menuLabels, docClick,
    callBubbleDivs } = H;

  // -- the affordance -------------------------------------------------------

  it("every bubble shape carries the dots affordance", async () => {
    await openShapes();
    const messages = messageDivs();
    expect(messages).toHaveLength(4);
    for (const wrapper of messages) {
      expect(wrapper.hasClass("chat-message")).toBeTruthy();
      const dots = dotsOf(wrapper);
      expect(dots).toBeTruthy();
    }
    // Exactly one dots per NON-tool-calling wrapper. The assistant-
    // with-tool-calls wrapper (index 2) is the exception: its run_command
    // call bubble is decorated with a registry action, so the wrapper
    // carries its own dots PLUS the per-call bubble's dots (two
    // surfaces: the message menu and the per-call tool menu).
    const plainShapes = [0, 1, 3];
    for (const index of plainShapes) {
      expect(messages[index].querySelectorAll(".chat-message-dots"))
        .toHaveLength(1);
    }
    const wrapper = messages[2];
    expect(wrapper.querySelectorAll(".chat-message-dots")).toHaveLength(2);
    // The second dots belongs to the decorated run_command call bubble,
    // leading its children (the per-call seat).
    const callBubble = callBubbleDivs(wrapper)[0];
    expect(callBubble.firstChild.hasClass("chat-message-dots")).toBeTruthy();
    expect(callBubble.firstChild.title).toBe("Tool actions");
    // The tool result's wrapper is collapsible and still carries one.
    expect(messages[3].hasClass("chat-message-collapsible")).toBeTruthy();
    expect(dotsOf(messages[3])).toBeTruthy();
  });

  it("the dots is an accessible, non-button icon with svg markup", async () => {
    await openShapes();
    const dots = dotsOf(messageDivs()[0]);
    // A clickable icon span, not a button element.
    expect(dots.tagName).toBe("SPAN");
    // Icon-only affordances need a name on both the tooltip and the a11y
    // tree (the svg inside is aria-hidden).
    expect(dots.getAttribute("aria-label")).toBe("Message actions");
    expect(dots.title).toBe("Message actions");
    // The icon() contract: the markup lands via innerHTML, and the svg
    // references the vertical-ellipsis sprite symbol.
    const html = dots.innerHTML;
    expect(html).toContain("<svg");
    expect(html).toContain("aria-hidden=\"true\"");
    expect(html).toContain("outline-ellipsis-vertical");
  });

  it("the role line's usage readout sits beside the affordance", async () => {
    await openShapes();
    const wrapper = messageDivs()[0];
    // The usage readout renders inside the role line...
    const usage = wrapper.querySelector(".chat-message-usage");
    expect(usage).toBeTruthy();
    // ...and the affordance is a sibling of the row content, not a
    // child of the readout (the CSS reserves the icon's strip via
    // the wrapper's padding-right, so the readout never overlaps it).
    expect(dotsOf(wrapper)).not.toBe(usage);
    expect(usage.find((c) => c.hasClass("chat-message-dots")))
      .toBeFalsy();
  });

  it("the hover-light-up and reserved-space CSS rules exist", async () => {
    // Structural CSS assertions (the css.test.js pattern): the hover
    // shift rides the established muted→text tokens and the wrapper's
    // right padding reserves the icon's strip.
    const css = require("fs").readFileSync(
      require("path").join(__dirname, "..", "static", "css", "chat.css"),
      "utf8");
    expect(css).toContain(".chat-message:hover .chat-message-dots");
    expect(css).toContain(".chat-message-dots {");
    expect(css).toMatch(/\.chat-message-dots\s*\{[^}]*position:\s*absolute/);
    // The wrapper is the positioning context with the reserved strip.
    expect(css).toMatch(/\.chat-message\s*\{[^}]*position:\s*relative/);
    expect(css).toMatch(/\.chat-message\s*\{[^}]*padding:\s*8px 24px/);
  });

  it("the dots rest at full-opacity muted, matching the chat-list row trigger", async () => {
    // Colour parity with .chat-row-menu-button (chat-sidebar-css.test.js):
    // the affordance rests at var(--muted) with NO opacity dimming, and
    // hover shifts it to var(--text) — the sidebar idiom exactly.
    const css = require("fs").readFileSync(
      require("path").join(__dirname, "..", "static", "css", "chat.css"),
      "utf8");
    const base = css.match(/\.chat-message-dots\s*\{([^}]*)\}/)[1];
    expect(base).toMatch(/color:\s*var\(--muted\)/);
    expect(base).not.toMatch(/opacity/);
    const hover = css.match(
      /\.chat-message:hover \.chat-message-dots\s*\{([^}]*)\}/)[1];
    expect(hover).toMatch(/color:\s*var\(--text\)/);
    expect(hover).not.toMatch(/opacity/);
  });

  // -- the menu ----------------------------------------------------------------

  it("the open menu rule carries width: max-content over its 140px floor", () => {
    // Structural CSS assertion (ruleBody pattern, chat-sidebar-css.test.js):
    // an absolutely-positioned shrink-to-fit box sizes against the
    // available width left of its inline `left` offset, so without an
    // explicit width the panel stretches from the seat point to the
    // transcript pane's right edge. width: max-content keeps the placed
    // width the natural content width (floored at min-width).
    const css = require("fs").readFileSync(
      require("path").join(__dirname, "..", "static", "css", "chat.css"),
      "utf8");
    const body = css.match(/\.chat-message-menu\s*\{([^}]*)\}/)[1];
    expect(body).toMatch(/width:\s*max-content/);
    expect(body).toMatch(/min-width:\s*140px/);
  });

  it("the dismissal wiring is the shared helper, not a hand-rolled pair", async () => {
    await openShapes();
    // Both menu modules delegate their document-level outside-click /
    // Escape dismissal to createPopoverMenuDismissModule (shared with
    // log-call-menu.js): this file's source must not hand-roll the
    // listener pair, and the factory must be declared.
    const source = require("fs").readFileSync(
      require("path").join(__dirname, "..", "static", "js",
        "chat-message-menu.js"), "utf8");
    expect(source).toContain("createPopoverMenuDismissModule");
    expect(source).not.toMatch(/document\.addEventListener/);
    const dismissPath = require("path").join(__dirname, "..", "static",
      "js", "popover-menu-dismiss.js");
    expect(require("fs").existsSync(dismissPath)).toBe(true);
  });

  it("clicking the dots opens the menu with the branch item", async () => {
    await openShapes();
    dotsOf(messageDivs()[1]).click();
    expect(menuLabels()).toEqual(["Branch from here"]);
    // The menu is a popover appended to the transcript container.
    const menu = openMenu();
    expect(menu.hasClass("popover")).toBeTruthy();
  });

  it("clicking the same dots again closes the menu", async () => {
    await openShapes();
    const dots = dotsOf(messageDivs()[1]);
    dots.click();
    expect(openMenu()).toBeTruthy();
    dots.click();
    expect(openMenu()).toBeFalsy();
  });

  it("an outside click and Escape both close the menu", async () => {
    await openShapes();
    dotsOf(messageDivs()[1]).click();
    expect(openMenu()).toBeTruthy();
    // Outside click: the harness's element click() stops at the root
    // element and never reaches document listeners, so the outside
    // click is simulated the way a real document-level click lands:
    // invoking the doc listeners with a target outside the menu.
    docClick(messageDivs()[1]);
    expect(openMenu()).toBeFalsy();
    // Re-open, then Escape: the keydown bubbles from the focused
    // element to the document. Simulated via the doc listeners, like
    // the outside click (a bare element keydown is dispatched by the
    // harness without an explicit target).
    dotsOf(messageDivs()[1]).click();
    expect(openMenu()).toBeTruthy();
    for (const fn of acc.dom.listeners.keydown || []) {
      fn({ key: "Escape", target: acc.dom.body });
    }
    expect(openMenu()).toBeFalsy();
  });

  it("a panel overflowing the viewport's right edge is shifted back in", async () => {
    await openShapes();
    // Simulate layout: the vm context's window (the shim) has no
    // innerWidth and the fake DOM has no rects, so the shared
    // helper's guards would silently skip it. Give the context window
    // a viewport width and a rect shim that reports the user bubble's
    // dots hugging the right edge (the real bug the shift fixes) with
    // a panel wider than the space to its right.
    const win = acc.ctx.window;
    const savedWidth = win.innerWidth;
    win.innerWidth = 1280;
    const dots = dotsOf(messageDivs()[0]);
    const host = acc.dom.getElementById("chat-messages");
    // The menu panel is constructed during the click, so it can't be
    // shimmable via the instance: patch the shared harness element
    // class so every element's rect follows the shims — the anchor and
    // host keep hand-set rects; any other element reports a fixed-width
    // panel positioned by its inline left (zero offsets read as a
    // zero-size box — the helper's no-layout skip — until the helper's
    // own write seats it).
    const saved = FakeElement.prototype.getBoundingClientRect;
    const rectWith = (width) => function () {
      if (this === dots) { return { left: 1000, top: 200, bottom: 300,
        right: 1016, width: 16, height: 100 }; }
      if (this === host) { return { left: 0, top: 0, width: 1016 };
      }
      const left = parseFloat(this.style.left) || 0;
      const top = parseFloat(this.style.top) || 0;
      return { left, top, bottom: top + 60, right: left + width,
        width, height: 60 };
    };
    FakeElement.prototype.getBoundingClientRect = rectWith(400);
    try {
      dots.click();
      const menu = openMenu();
      expect(menu).toBeTruthy();
      // Anchor left 1000 (icon 1000 - host 0) + panel width 400 =
      // right 1400 > 1280: the helper shifts the panel left so its
      // right edge lands exactly at the viewport edge (left 880).
      expect(menu.style.left).toBe("880px");
      // A menu that fits is left untouched.
      dots.click();
      FakeElement.prototype.getBoundingClientRect = rectWith(100);
      dots.click();
      const menu2 = openMenu();
      expect(menu2.style.left).toBe("1000px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = saved;
      win.innerWidth = savedWidth;
    }
  });

  it("seats the menu in content coordinates when the transcript is scrolled", async () => {
    await openShapes();
    const dots = dotsOf(messageDivs()[0]);
    const host = acc.dom.getElementById("chat-messages");
    // The panel is absolutely positioned inside the scrollable host,
    // so its offsets must be in CONTENT coordinates: a scrolled
    // transcript otherwise seats the menu above the visible area
    // (the click appears to do nothing).
    host.scrollTop = 250;
    // The shim lacks getBoundingClientRect (open() skips measurement
    // without it), so patch it like the shift test: the anchor reports
    // a fixed bottom, the host reports a zero origin, and the panel
    // measures as a real box (the helper's no-layout skip reads a
    // zero-size rect).
    const win = acc.ctx.window;
    const savedHeight = win.innerHeight;
    win.innerHeight = 900;
    const saved = FakeElement.prototype.getBoundingClientRect;
    FakeElement.prototype.getBoundingClientRect = function () {
      if (this === dots) { return { left: 100, top: 200, bottom: 300,
        right: 116, width: 16, height: 100 }; }
      if (this === host) { return { left: 0, top: 0, width: 1016 };
      }
      const left = parseFloat(this.style.left) || 0;
      const top = parseFloat(this.style.top) || 0;
      return { left, top, right: left + 140, bottom: top + 60,
        width: 140, height: 60 };
    };
    try {
      dots.click();
      const menu = openMenu();
      expect(menu).toBeTruthy();
      // top = anchor.bottom (300) - host.top (0) + scrollTop (250)
      // + the 4px gap.
      expect(menu.style.top).toBe("554px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = saved;
      win.innerHeight = savedHeight;
      host.scrollTop = 0;
    }
  });

  it("flips the menu above the dots icon near the viewport bottom", async () => {
    await openShapes();
    const dots = dotsOf(messageDivs()[0]);
    const host = acc.dom.getElementById("chat-messages");
    // A low anchor in a short viewport: the below seat (icon bottom
    // 360 + 4 + panel height 60 = 424) clips the 400 bottom, so the
    // shared helper flips the menu above the icon — its bottom edge
    // lands 4px over the icon's top edge (300 - 60 - 4 = 236).
    const win = acc.ctx.window;
    const savedHeight = win.innerHeight;
    win.innerHeight = 400;
    const saved = FakeElement.prototype.getBoundingClientRect;
    FakeElement.prototype.getBoundingClientRect = function () {
      if (this === dots) { return { left: 100, top: 300, bottom: 360,
        right: 116, width: 16, height: 60 }; }
      if (this === host) { return { left: 0, top: 0, width: 1016 };
      }
      const left = parseFloat(this.style.left) || 0;
      const top = parseFloat(this.style.top) || 0;
      return { left, top, right: left + 140, bottom: top + 60,
        width: 140, height: 60 };
    };
    try {
      dots.click();
      const menu = openMenu();
      expect(menu).toBeTruthy();
      expect(menu.style.top).toBe("236px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = saved;
      win.innerHeight = savedHeight;
    }
  });
});

run();
