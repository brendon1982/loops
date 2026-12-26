"use strict";

// Tests for the per-message overflow affordance and its menu
// (static/js/chat-messages.js buildDotsAffordance +
// static/js/chat-message-menu.js): the dots icon on every bubble
// shape, the menu's open/dismissal, and the branch flow's POST and
// error surfacing.

const { describe, it, expect, flush, run, FakeElement } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture } =
  require("./chat-test-helpers.js");

describe("Chat message overflow menu: dots affordance + branch flow", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: read inside each test (not at import time) so
  // they track the current boot (see chat-test-helpers.js).
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, ctx = acc.ctx, chat = acc.chat;
  let confirmDialog = acc.confirmDialog, fetchMock = acc.fetchMock,
    streamStub = acc.streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM.
    dom = acc.dom; ctx = acc.ctx; chat = acc.chat;
    confirmDialog = acc.confirmDialog; fetchMock = acc.fetchMock;
    streamStub = acc.streamStub;
    return p;
  };

  // A four-shape transcript: a user message (with usage), an assistant
  // prose reply, an assistant message carrying tool calls, and a tool
  // result — every bubble shape the builder supports, so the affordance
  // tests cover them all in one boot.
  const SHAPES_CHAT = {
    id: "c1", title: "First", created: 100, updated: 200,
    messages: [
      { seq: 1, role: "user", content: "list files",
        usage: { prompt_tokens: 5800, completion_tokens: 67 } },
      { seq: 2, role: "assistant", content: "Sure, running now." },
      { seq: 3, role: "assistant", content: "",
        tool_calls: [
          { id: "call_1", function: {
            name: "run_command",
            arguments: JSON.stringify({ command: "ls -la" }),
          } },
        ] },
      { seq: 4, role: "tool", tool_call_id: "call_1",
        content: "total 0\n-rw-r--r-- 1 a a 0 Dec 8 10:00 f.txt" },
    ],
  };

  function messageDivs() {
    return dom.getElementById("chat-messages").children;
  }

  // Boot a four-shape transcript open in c1.
  async function openShapes() {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: SHAPES_CHAT },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
  }

  // The dots affordance of one wrapper.
  function dotsOf(wrapper) {
    return wrapper.find((c) => c.hasClass("chat-message-dots"));
  }

  // The open menu panel (appended to the transcript container) and its
  // option labels, in order.
  function openMenu() {
    return dom.getElementById("chat-messages").querySelector(".chat-message-menu");
  }
  function menuLabels() {
    const menu = openMenu();
    if (!menu) return null;
    return menu.querySelectorAll(".chat-message-menu-item")
      .map((el) => el.textContent);
  }

  // Fire the document-level click handlers directly: the harness's
  // element click() bubbles ancestors but never dispatches to the
  // document, so an outside click is simulated by invoking the doc
  // listeners the way a real document-level click would.
  function docClick(target) {
    for (const fn of dom.listeners.click || []) fn({ target });
  }

  // -- the affordance -------------------------------------------------------

  it("every bubble shape carries the dots affordance", async () => {
    await openShapes();
    const messages = messageDivs();
    expect(messages).toHaveLength(4);
    for (const wrapper of messages) {
      expect(wrapper.hasClass("chat-message")).toBeTruthy();
      const dots = dotsOf(wrapper);
      expect(dots).toBeTruthy();
      // Exactly one dots per wrapper: the nested tool bubbles inside
      // the assistant-with-tool-calls wrapper share its seq and must
      // not carry their own.
      expect(wrapper.querySelectorAll(".chat-message-dots")).toHaveLength(1);
    }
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
    for (const fn of dom.listeners.keydown || []) {
      fn({ key: "Escape", target: dom.body });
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
    const host = dom.getElementById("chat-messages");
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
    const host = dom.getElementById("chat-messages");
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
    const host = dom.getElementById("chat-messages");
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

  // -- the branch flow ---------------------------------------------------------

  it("the branch item POSTs atSeq and opens the new chat", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/branch$/, status: 201,
        body: { id: "c3", title: "Branch: First", position: 3 } },
      // The open path (chat-actions.js open) refetches the new chat.
      { method: "GET", url: "/api/chats/c3", body: {
        id: "c3", title: "Branch: First", created: 500, updated: 500,
        messages: [
          { seq: 1, role: "user", content: "hello" },
          { seq: 2, role: "assistant", content: "hi there" },
        ] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // Cut at the assistant reply: its seq (2) is the atSeq.
    dotsOf(messageDivs()[1]).click();
    openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    await flush();
    // The POST fired once against the open chat with the cut point.
    const branches = fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/branch$/.test(c.url));
    expect(branches).toHaveLength(1);
    expect(JSON.parse(branches[0].options.body)).toEqual({ atSeq: 2 });
    // The success path opened the new chat: it is the selection and the
    // title bar reflects it.
    expect(chat.state.selected).toBe("c3");
    expect(dom.getElementById("chat-title").textContent)
      .toContain("Branch: First");
  });

  it("an invalid cut surfaces the server's error and stays put", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/branch$/, status: 400,
        body: { error: "Cannot branch at seq 99" } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dotsOf(messageDivs()[0]).click();
    openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    // The server's message reaches the user through the error toast;
    // no silent failure, and the open chat is untouched.
    expect(acc.toastTexts).toEqual(["Cannot branch at seq 99"]);
    expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
    expect(chat.state.selected).toBe("c1");
  });
});

run();
