"use strict";

// Tests for the per-call tool actions (static/js/chat-messages-call-
// bubbles.js decorateCallBubble + static/js/chat-message-tool-actions.js
// + the ephemeral readout in chat-message-explanation.js): the
// run_command call bubble's own dots + right-click menu carrying ONLY
// "Explain", a mixed multi-call message pairing the right call id with
// the action, and the unchanged tool-RESULT wrapper menu ("View image"
// per attachment + the path fallback). Shares the boot fixture and
// helpers with the chat-message-menu split files
// (chat-message-menu-test-helpers.js).

const { describe, it, expect, run, flush } = require("./harness.js");
const H = require("./chat-message-menu-test-helpers.js");
const { acc } = H;
const { chatsFixture } = require("./chat-test-helpers.js");

// A transcript exercising every tool shape the registry reacts to: a
// run_command call + result, a read_image call + result WITH
// attachments, a read_image result WITHOUT attachments, a plain
// read_file call (no action for it), and a MULTI-CALL message (a
// read_file call BEFORE a run_command call — the wrong-target
// regression shape: Explain must pair with the SECOND call's id).
const TOOLS_CHAT = {
  id: "c1", title: "First", created: 100, updated: 200,
  messages: [
    { seq: 1, role: "assistant", content: "",
      tool_calls: [
        { id: "call_run", function: {
          name: "run_command",
          arguments: JSON.stringify({ command: "ls -la" }),
        } },
      ] },
    { seq: 2, role: "tool", tool_call_id: "call_run", content: "f.txt" },
    { seq: 3, role: "assistant", content: "",
      tool_calls: [
        { id: "call_img", function: {
          name: "read_image",
          arguments: JSON.stringify({ path: "a.png" }),
        } },
      ] },
    { seq: 4, role: "tool", tool_call_id: "call_img", content: "read ok",
      attachments: [
        { name: "a.png", mime: "image/png", data: "AAA" },
        { name: "b.png", mime: "image/png", data: "BBB" },
      ] },
    { seq: 5, role: "tool", tool_call_id: "call_img", content: "read ok",
      attachments: [] },
    { seq: 6, role: "assistant", content: "",
      tool_calls: [
        { id: "call_file", function: {
          name: "read_file",
          arguments: JSON.stringify({ path: "notes.txt" }),
        } },
      ] },
    { seq: 7, role: "assistant", content: "",
      tool_calls: [
        { id: "call_file2", function: {
          name: "read_file",
          arguments: JSON.stringify({ path: "other.txt" }),
        } },
        { id: "call_run2", function: {
          name: "run_command",
          arguments: JSON.stringify({ command: "pwd" }),
        } },
      ] },
  ],
};

// Boot the tool-shape transcript open in c1.
async function openTools() {
  await acc.setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: TOOLS_CHAT },
    // The explain endpoint: a successful explanation. The failure
    // test boots its own transcript with a failing route (installFetch
    // matches the FIRST matching route, so a pushed route would sit
    // behind this one).
    { method: "POST", url: "/api/chats/c1/explain-command",
      body: { explanation: "Lists the directory contents." } },
  ]);
  await acc.chat.refresh();
  acc.dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
}

// The wrapper at one transcript index.
function wrapperAt(index) {
  return acc.dom.getElementById("chat-messages").children[index];
}

// Drive a per-call surface the way production does: the call bubble's
// dots click (through deps.onMessageMenu with the call context).
function callMenuViaDots(bubbleDiv) {
  const dots = H.dotsIn(bubbleDiv);
  if (!dots) throw new Error("no dots affordance on the call bubble");
  dots.click();
}

// Right-click one element (the harness's dispatchEvent bubbles and
// retargets event.target to the source node — the real-browser shape
// the per-call handler's stopPropagation depends on).
function contextmenuOn(el, x, y) {
  const event = { type: "contextmenu", defaultPrevented: false };
  if (x !== undefined) event.clientX = x;
  if (y !== undefined) event.clientY = y;
  event.preventDefault = () => { event.defaultPrevented = true; };
  el.dispatchEvent(event);
  return event;
}

describe("Chat message menu: per-call tool actions", () => {
  // -- the per-call affordances ---------------------------------------------

  it("the run_command call bubble carries dots, the call id and the tool name", async () => {
    await openTools();
    const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
    expect(bubbleDiv.dataset.toolName).toBe("run_command");
    expect(bubbleDiv.dataset.toolCallId).toBeUndefined();
    const bubble = H.toolBubbleOf(bubbleDiv);
    expect(bubble.dataset.toolCallId).toBe("call_run");
    const dots = H.dotsIn(bubbleDiv);
    expect(dots).toBeTruthy();
    expect(dots.getAttribute("aria-label")).toBe("Tool actions");
  });

  it("the run_command bubble's menu shows ONLY Explain (no Branch)", async () => {
    await openTools();
    const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
    callMenuViaDots(bubbleDiv);
    expect(H.menuLabels()).toEqual(["Explain"]);
  });

  it("clicking Explain POSTs the correct tool_call_id", async () => {
    await openTools();
    acc.fetchMock.calls.length = 0;
    const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
    callMenuViaDots(bubbleDiv);
    H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    const post = acc.fetchMock.calls
      .filter((c) => c.url === "/api/chats/c1/explain-command");
    expect(post).toHaveLength(1);
    expect(JSON.parse(post[0].options.body)).toEqual({
      tool_call_id: "call_run",
    });
  });

  it("the readout lands under the explained call's bubble", async () => {
    await openTools();
    const wrapper = wrapperAt(0);
    const bubbleDiv = H.callBubbleDivs(wrapper)[0];
    callMenuViaDots(bubbleDiv);
    H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    // The readout is a transcript-level sibling seated right after
    // the call's bubble wrapper — under the RIGHT bubble, not under
    // the assistant wrapper.
    const readout = bubbleDiv.nextSibling;
    expect(readout.hasClass("chat-message-explanation")).toBeTruthy();
    expect(readout.dataset.explanationOf).toBe("call_run");
    expect(readout.querySelector(".chat-message-explanation-label").textContent)
      .toBe("Explaining ls -la");
    expect(readout.querySelector(".chat-message-explanation-body").innerHTML)
      .toContain("Lists the directory contents.");
  });

  it("a read_file call bubble gets NO dots and its right-click stays native", async () => {
    await openTools();
    const bubbleDiv = H.callBubbleDivs(wrapperAt(5))[0];
    expect(bubbleDiv.dataset.toolName).toBe("read_file");
    expect(H.dotsIn(bubbleDiv)).toBeFalsy();
    const event = contextmenuOn(bubbleDiv, 150, 150);
    // The wrapper's handler drops the event (isToolBubbleEvent), so
    // neither the menu opens nor the default is prevented.
    expect(event.defaultPrevented).toBe(false);
    expect(H.openMenu()).toBeFalsy();
  });

  it("the read_image call bubble gets NO dots (no call-side action)", async () => {
    await openTools();
    const bubbleDiv = H.callBubbleDivs(wrapperAt(2))[0];
    expect(H.dotsIn(bubbleDiv)).toBeFalsy();
  });

  it("right-clicking a decorated call bubble opens its per-call menu at the cursor", async () => {
    await openTools();
    const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
    const event = contextmenuOn(bubbleDiv, 200, 120);
    expect(event.defaultPrevented).toBe(true);
    expect(H.menuLabels()).toEqual(["Explain"]);
  });

  it("the wrapper menu on a tool-carrying assistant message shows ONLY Branch", async () => {
    await openTools();
    // The wrapper's own dots (right-click on its role-line area is
    // covered in the contextmenu split file): the type actions moved
    // to the call bubbles.
    const wrapper = wrapperAt(0);
    H.dotsOf(wrapper).click();
    expect(H.menuLabels()).toEqual(["Branch from here"]);
  });

  // -- the multi-call regression (wrong-target id pairing, pinned dead) ------

  it("a mixed message offers Explain only on the run_command bubble, with that call's id", async () => {
    await openTools();
    const wrapper = wrapperAt(6);
    const bubbles = H.callBubbleDivs(wrapper);
    expect(bubbles).toHaveLength(2);
    // The read_file bubble (first) has no affordance...
    expect(H.dotsIn(bubbles[0])).toBeFalsy();
    // ...the run_command bubble (second) carries Explain.
    callMenuViaDots(bubbles[1]);
    expect(H.menuLabels()).toEqual(["Explain"]);
    acc.fetchMock.calls.length = 0;
    H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    // The POST carried the SECOND call's id — the action is built
    // from the call object, so the first call's id can never pair
    // with Explain.
    const post = acc.fetchMock.calls
      .filter((c) => c.url === "/api/chats/c1/explain-command");
    expect(post).toHaveLength(1);
    expect(JSON.parse(post[0].options.body)).toEqual({
      tool_call_id: "call_run2",
    });
    // The readout landed under the second bubble.
    const readout = bubbles[1].nextSibling;
    expect(readout.hasClass("chat-message-explanation")).toBeTruthy();
    expect(readout.dataset.explanationOf).toBe("call_run2");
    expect(readout.querySelector(".chat-message-explanation-label").textContent)
      .toBe("Explaining pwd");
  });

  // -- the tool-RESULT wrapper path (unchanged) ------------------------------

  it("a read_image result with attachments offers View image per attachment", async () => {
    await openTools();
    H.dotsOf(wrapperAt(3)).click();
    const menu = H.openMenu();
    expect(menu).toBeTruthy();
    const labels = menu.querySelectorAll(".chat-message-menu-item")
      .map((el) => el.textContent);
    // The fixed branch entry, the group header's items, nothing else.
    expect(labels).toEqual(["Branch from here", "a.png", "b.png"]);
    const header = menu.querySelector(".chat-message-menu-label");
    expect(header.textContent).toBe("View image");
  });

  it("a read_image result without attachments falls back to the call's path", async () => {
    await openTools();
    // The provider dropped the images (deliberate drop in
    // chat_engine/tool_batch.py): the snapshot branch has nothing to
    // offer, but the matching assistant call's path argument yields
    // one row — the guarded image route for that path.
    H.dotsOf(wrapperAt(4)).click();
    expect(H.menuLabels()).toEqual(["Branch from here", "a.png"]);
    const menu = H.openMenu();
    const labels = menu.querySelectorAll(".chat-message-menu-label")
      .map((el) => el.textContent);
    expect(labels).toEqual(["View image"]);
  });

  it("the path-fallback row opens the guarded image route in the lightbox", async () => {
    await openTools();
    const lightbox = acc.dom.getElementById("chat-lightbox");
    const lightboxImg = acc.dom.getElementById("chat-lightbox-img");
    H.dotsOf(wrapperAt(4)).click();
    const items = H.openMenu().querySelectorAll(".chat-message-menu-item");
    items[1].click();
    // The menu closed on activation; the lightbox shows the route
    // URL (the row hands the URL to the shared lightbox — no fetch,
    // the img element loads it).
    expect(H.openMenu()).toBeFalsy();
    expect(lightbox.hidden).toBe(false);
    expect(lightboxImg.src).toBe(
      "/api/chat-image?path=" + encodeURIComponent("a.png"));
    expect(lightboxImg.alt).toBe("a.png");
  });

  it("a run_command result wrapper offers Branch only (no Explain on results)", async () => {
    await openTools();
    // Index 1 is the run_command RESULT: no attachments, no Explain
    // (Explain lives on the call bubble) — branch only.
    H.dotsOf(wrapperAt(1)).click();
    expect(H.menuLabels()).toEqual(["Branch from here"]);
  });

  it("a View image row opens the shared lightbox on its attachment", async () => {
    await openTools();
    const lightbox = acc.dom.getElementById("chat-lightbox");
    const lightboxImg = acc.dom.getElementById("chat-lightbox-img");
    H.dotsOf(wrapperAt(3)).click();
    const items = H.openMenu().querySelectorAll(".chat-message-menu-item");
    // The second item is the first attachment (the first is Branch).
    items[1].click();
    // The menu closed on activation; the lightbox shows the attachment.
    expect(H.openMenu()).toBeFalsy();
    expect(lightbox.hidden).toBe(false);
    expect(lightboxImg.src).toContain("data:image/png;base64,AAA");
  });

  // -- Explain failure + ephemerality ----------------------------------------

  it("a failed explain toasts the server's message and renders nothing", async () => {
    // A failing explain route (502 + the model's error message): the
    // toast surfaces it and no readout renders.
    await acc.setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: TOOLS_CHAT },
      { method: "POST", url: "/api/chats/c1/explain-command",
        status: 502, body: { error: "model is down" } },
    ]);
    await acc.chat.refresh();
    acc.dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    acc.fetchMock.calls.length = 0;
    const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
    callMenuViaDots(bubbleDiv);
    H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    // No readout rendered: the transcript holds the seven message
    // wrappers only (a readout would be an eighth child; the closed
    // menu is detached, so it never shows in the live children).
    expect(Array.from(acc.dom.getElementById("chat-messages").children))
      .toHaveLength(7);
    expect(acc.toastTexts).toContain("model is down");
    const errorCard = Array.from(acc.toastCards)
      .find((c) => c.hasClass("error"));
    expect(errorCard).toBeTruthy();
  });

  // -- the in-flight "Analyzing…" placeholder ------------------------------

  it("clicking Explain seats the Analyzing… placeholder under the call's bubble", async () => {
    // The explain endpoint answers late (the fetch override settles by
    // hand): the click must show the pending card immediately — same
    // shape as the readout, muted "Analyzing…" body.
    await openTools();
    const deferred = acc.deferExplainFetch();
    try {
      const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
      callMenuViaDots(bubbleDiv);
      H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
      await flush();
      // The card seats right after the call's collapsible bubble div
      // within its wrapper (the anchor the readout tests assert on).
      const card = bubbleDiv.nextSibling;
      expect(card.hasClass("chat-message-explanation")).toBeTruthy();
      expect(card.dataset.explanationOf).toBe("call_run");
      expect(card.querySelector(".chat-message-explanation-label").textContent)
        .toBe("Explaining ls -la");
      const body = card.querySelector(".chat-message-explanation-body");
      expect(body.textContent).toBe("Analyzing\u2026");
      expect(body.hasClass("pending")).toBeTruthy();
      // The request went to the explained call's endpoint.
      const post = deferred.calls
        .filter((c) => c.url === "/api/chats/c1/explain-command");
      expect(post).toHaveLength(1);
      expect(JSON.parse(post[0].options.body)).toEqual({
        tool_call_id: "call_run",
      });
    } finally {
      deferred.resolveWith({ explanation: "ignored" });
      deferred.restore();
    }
  });

  it("the resolved answer replaces the placeholder with one card", async () => {
    await openTools();
    const deferred = acc.deferExplainFetch();
    try {
      const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
      callMenuViaDots(bubbleDiv);
      H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
      await flush();
      const pendingBody = bubbleDiv.nextSibling
        .querySelector(".chat-message-explanation-body");
      expect(pendingBody.hasClass("pending")).toBeTruthy();
      deferred.resolveWith({ explanation: "Lists the directory contents." });
      await flush();
      // One card only: the readout took the placeholder's seat.
      const card = bubbleDiv.nextSibling;
      expect(card.hasClass("chat-message-explanation")).toBeTruthy();
      expect(card.dataset.explanationOf).toBe("call_run");
      expect(card.querySelector(".chat-message-explanation-label").textContent)
        .toBe("Explaining ls -la");
      const body = card.querySelector(".chat-message-explanation-body");
      expect(body.hasClass("pending")).toBeFalsy();
      expect(body.innerHTML).toContain("Lists the directory contents.");
      const after = bubbleDiv.nextSibling.nextSibling;
      expect(after === null || after.nodeType !== 1
        || !after.hasClass("chat-message-explanation")).toBe(true);
    } finally {
      deferred.restore();
    }
  });

  it("a failed explain removes the placeholder and toasts the server's message", async () => {
    await openTools();
    const deferred = acc.deferExplainFetch();
    try {
      const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
      callMenuViaDots(bubbleDiv);
      H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
      await flush();
      const pendingBody = bubbleDiv.nextSibling
        .querySelector(".chat-message-explanation-body");
      expect(pendingBody.hasClass("pending")).toBeTruthy();
      deferred.rejectWith("model is down");
      await flush();
      // The placeholder is gone (no explanation card sits under the
      // call's bubble) and the failure signal is the toast.
      const freshSibling = bubbleDiv.nextSibling;
      expect(freshSibling
        && freshSibling.hasClass("chat-message-explanation")).toBeFalsy();
      expect(acc.toastTexts).toContain("model is down");
      const errorCard = Array.from(acc.toastCards)
        .find((c) => c.hasClass("error"));
      expect(errorCard).toBeTruthy();
    } finally {
      deferred.restore();
    }
  });

  it("the explanation is ephemeral: gone on chat re-open", async () => {
    await openTools();
    const bubbleDiv = H.callBubbleDivs(wrapperAt(0))[0];
    callMenuViaDots(bubbleDiv);
    H.openMenu().querySelectorAll(".chat-message-menu-item")[0].click();
    await flush();
    expect(bubbleDiv.nextSibling.hasClass("chat-message-explanation"))
      .toBeTruthy();
    // A full re-render rebuilds the thread from the stored messages:
    // the readout is DOM only, so it does not survive.
    await acc.chat.refresh();
    acc.dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const fresh = H.callBubbleDivs(wrapperAt(0))[0];
    // A re-render that rebuilt the transcript may leave the fresh
    // bubble as its parent's LAST child — then nextSibling is null,
    // which is the same "no readout" outcome. Only a sibling that is
    // present AND an explanation card would be a failure.
    const freshSibling = fresh.nextSibling;
    expect(freshSibling && freshSibling.hasClass("chat-message-explanation"))
      .toBeFalsy();
  });
});

run();