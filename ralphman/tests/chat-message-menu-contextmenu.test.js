"use strict";

// Right-click path and branch-flow tests for the per-message menu
// (static/js/chat-messages.js buildMessageNode's contextmenu handler
// + static/js/chat-message-menu.js point anchoring + chat-messages.js
// buildDotsAffordance's branch flow). Split by area from the former
// monolithic file: the dots affordance and seating tests live in the
// sibling chat-message-menu.test.js; both share the fixtures and
// helpers in chat-message-menu-test-helpers.js.

const { describe, it, expect, flush, run, FakeElement } =
  require("./harness.js");
const { CHAT_C1, chatsFixture } = require("./chat-test-helpers.js");
const H = require("./chat-message-menu-test-helpers.js");

describe("Chat message menu: right-click path + branch flow", () => {
  const acc = H.acc;
  const { openShapes, messageDivs, dotsOf, openMenu,
    menuLabels, contextmenuAt, toolBubbleOf, callBubbleDivs, docClick } = H;
  const baseSetup = acc.setup;
  let dom, chat, fetchMock;
  const _setup = baseSetup;
  // Re-read the per-boot accessors after every setup (same refresh
  // rationale as chat-status-list-paging.test.js).
  function setup(routes) {
    const p = _setup(routes);
    dom = acc.dom; chat = acc.chat; fetchMock = acc.fetchMock;
    return p;
  }

  // -- the right-click path ------------------------------------------------------

  it("right-clicking a bubble opens the same menu the dots open", async () => {
    await openShapes();
    const messages = messageDivs();
    // A user bubble and an assistant prose bubble: same option list as
    // the dots affordance, appended to the transcript container.
    for (const index of [0, 1]) {
      const event = contextmenuAt(messages[index], 300, 200);
      expect(event.defaultPrevented).toBe(true);
      expect(menuLabels()).toEqual(["Branch from here"]);
      const menu = openMenu();
      expect(menu.hasClass("popover")).toBeTruthy();
      expect(menu.parentNode).toBe(messages[index].parentNode);
    }
  });

  it("right-clicking the role line area of a tool-calling wrapper opens the message menu", async () => {
    await openShapes();
    // The assistant-with-tool-calls wrapper (index 2) carries its role
    // line, prose area and nested tool bubbles under ONE wrapper: the
    // contextmenu target is a non-tool child (the role line's node),
    // so the menu path stands.
    const wrapper = messageDivs()[2];
    expect(toolBubbleOf(wrapper)).toBeTruthy();
    const roleLine = wrapper.querySelector(".chat-message-role");
    expect(roleLine).toBeTruthy();
    const event = contextmenuAt(roleLine, 120, 80);
    expect(event.defaultPrevented).toBe(true);
    // The wrapper-level menu is MESSAGE-scoped: "Branch from here"
    // only. The wrapper carries a run_command call, but its Explain
    // action lives on the decorated call bubble (see the sibling
    // tool-actions test file), not on this menu.
    expect(menuLabels()).toEqual(["Branch from here"]);
  });

  it("the decorated run_command bubble opens its per-call menu; the tool result keeps the native one", async () => {
    await openShapes();
    const messages = messageDivs();
    // The run_command call bubble inside the assistant-with-tool-calls
    // wrapper is DECORATED (the registry yields Explain for it): the
    // right-click opens the per-call menu — the native menu is NOT
    // suppressed and the wrapper's handler never sees the event (the
    // bubble's own handler stops propagation).
    const callBubble = callBubbleDivs(messages[2])[0];
    let event = contextmenuAt(callBubble, 150, 150);
    expect(event.defaultPrevented).toBe(true);
    expect(menuLabels()).toEqual(["Explain"]);
    // Close the menu (an outside click is the document-level dismissal)
    // before the next assertion, so it cannot masquerade as a second
    // open menu.
    docClick(messages[2]);
    expect(openMenu()).toBeFalsy();
    // The tool-result wrapper (index 3) IS its bubble: no menu of its
    // own — the native context menu stands.
    expect(messages[3].hasClass("chat-message-collapsible")).toBeTruthy();
    event = contextmenuAt(messages[3], 150, 250);
    expect(event.defaultPrevented).toBe(false);
    expect(openMenu()).toBeFalsy();
  });

  it("a right-click without cursor coordinates falls back to the node anchor", async () => {
    await openShapes();
    // The shim/test case: no clientX/clientY on the event — the menu
    // still opens, anchored to the wrapper node (the dots seating).
    const event = contextmenuAt(messageDivs()[1]);
    expect(event.defaultPrevented).toBe(true);
    expect(menuLabels()).toEqual(["Branch from here"]);
    expect(openMenu()).toBeTruthy();
  });

  it("a right-click near the viewport bottom-right flips the panel to the cursor", async () => {
    await openShapes();
    const host = acc.dom.getElementById("chat-messages");
    // Fake layout: a 500x400 viewport, the host at the origin, and the
    // panel measuring as a real box (140x60) at its inline offsets.
    // The cursor at (450, 380) would seat a bottom-right panel past
    // both edges, so the helper flips: top edge 380 - 60 = 320, left
    // edge 450 - 140 = 310.
    const win = acc.ctx.window;
    const saved = { w: win.innerWidth, h: win.innerHeight,
                    rect: FakeElement.prototype.getBoundingClientRect };
    win.innerWidth = 500;
    win.innerHeight = 400;
    FakeElement.prototype.getBoundingClientRect = function () {
      if (this === host) {
        return { left: 0, top: 0, width: 500, height: 400,
                 right: 500, bottom: 400 };
      }
      if (!this.hasClass || !this.hasClass("chat-message-menu")) {
        return undefined;
      }
      if (!this.parentNode) {
        return { left: 0, top: 0, width: 0, height: 0,
                 right: 0, bottom: 0 };
      }
      const left = parseFloat(this.style.left) || 0;
      const top = parseFloat(this.style.top) || 0;
      return { left, top, width: 140, height: 60,
               right: left + 140, bottom: top + 60 };
    };
    try {
      contextmenuAt(messageDivs()[1], 450, 380);
      const menu = openMenu();
      expect(menu).toBeTruthy();
      expect(menu.style.left).toBe("310px");
      expect(menu.style.top).toBe("320px");
    } finally {
      win.innerWidth = saved.w;
      win.innerHeight = saved.h;
      FakeElement.prototype.getBoundingClientRect = saved.rect;
    }
  });

  // -- the branch flow ---------------------------------------------------------

  it("the branch item works from the right-click path", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/branch$/, status: 201,
        body: { id: "c3", title: "Branch: First", position: 2 } },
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
    // Right-click the assistant reply and pick "Branch from here": the
    // same flow the dots path runs.
    contextmenuAt(messageDivs()[1], 200, 100);
    expect(menuLabels()).toEqual(["Branch from here"]);
    openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    await flush();
    const branches = fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/branch$/.test(c.url));
    expect(branches).toHaveLength(1);
    expect(JSON.parse(branches[0].options.body)).toEqual({ atSeq: 2 });
    expect(chat.state.selected).toBe("c3");
    expect(dom.getElementById("chat-title").textContent)
      .toContain("Branch: First");
  });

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
