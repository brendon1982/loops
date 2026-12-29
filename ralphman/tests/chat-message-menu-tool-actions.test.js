"use strict";

// Tests for the per-message menu's type-specific actions
// (static/js/chat-message-tool-actions.js + the wrapper annotations in
// chat-messages.js buildMessageNode + the ephemeral readout in
// chat-message-explanation.js): "View image" on a read_image tool
// result carrying attachments, "Explain" on a run_command tool-call
// wrapper. Shares the boot fixture and helpers with the chat-message-
// menu split files (chat-message-menu-test-helpers.js).

const { describe, it, expect, run, flush } = require("./harness.js");
const H = require("./chat-message-menu-test-helpers.js");
const { acc } = H;
const { chatsFixture } = require("./chat-test-helpers.js");

// A transcript exercising every tool shape the registry reacts to: a
// run_command call + result, a read_image call + result WITH
// attachments, a read_image result WITHOUT attachments, and a plain
// read_file call (no action for it yet).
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

// Drive the per-message menu on one wrapper the way production does
// (dots click through deps.onMessageMenu): the wrapper's `.find` is
// shadowed to undefined first, so the menu machinery must never lean
// on the harness's element-level `.find` dialect.
function menuViaDots(wrapper) {
  // The harness's dotsOf leans on wrapper.find, so the dots node is
  // located with a plain children scan (the wrapper's dots span is a
  // direct child) before .find is shadowed off.
  let dots = null;
  for (const child of Array.from(wrapper.children)) {
    if (child.hasClass("chat-message-dots")) { dots = child; break; }
  }
  if (!dots) throw new Error("no dots affordance on the wrapper");
  wrapper.find = undefined;
  dots.click();
}

// The first menu item button of the open menu.
function firstItem() {
  const menu = H.openMenu();
  return menu && menu.querySelectorAll(".chat-message-menu-item")[0];
}

describe("Chat message menu: type-specific tool actions", () => {
  // -- the wrappers carry the annotations ------------------------------------

  it("the tool result wrapper carries the resolved tool name", async () => {
    await openTools();
    expect(wrapperAt(1).dataset.toolName).toBe("run_command");
    expect(wrapperAt(3).dataset.toolName).toBe("read_image");
  });

  it("the tool-call bubble carries its call id", async () => {
    await openTools();
    const wrapper = wrapperAt(0);
    const bubble = wrapper.find((c) => c.tagName === "TOOL-BUBBLE");
    expect(bubble.dataset.toolCallId).toBe("call_run");
  });

  it("the Explain builder resolves the call id on wrappers without .find", async () => {
    // Regression guard for a shim-vs-browser divergence: the builder
    // once probed the wrapper with `typeof div.find === "function"`
    // and searched with `div.find(...)`. A real message wrapper is an
    // HTMLDivElement, which has no `.find` at all (Array.prototype
    // methods are not on DOM nodes), so the guard returned null and
    // the Explain row vanished silently in a real browser. The test
    // harness's fake elements DO speak that wrong dialect, so the
    // wrapper is rebuilt here with `.find` shadowed to undefined —
    // the browser-faithful shape (it lives on FakeElement's
    // prototype, so delete cannot remove it) — before the menu is
    // driven on it.
    await openTools();
    const wrapper = wrapperAt(0);
    expect(typeof wrapper.find).toBe("function"); // harness dialect
    menuViaDots(wrapper);
    expect(typeof wrapper.find).toBe("undefined"); // browser shape
    const items = H.openMenu().querySelectorAll(".chat-message-menu-item");
    expect(items.map((el) => el.textContent))
      .toEqual(["Branch from here", "Explain"]);
    items[1].click();
    await flush();
    const post = acc.fetchMock.calls
      .filter((c) => c.url === "/api/chats/c1/explain-command");
    expect(post).toHaveLength(1);
    expect(JSON.parse(post[0].options.body)).toEqual({
      tool_call_id: "call_run",
    });
    // The readout landed under the wrapper the menu was built for.
    const readout = wrapper.nextSibling;
    expect(readout.hasClass("chat-message-explanation")).toBeTruthy();
    expect(readout.dataset.explanationOf).toBe("call_run");
  });

  // -- View image ------------------------------------------------------------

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

  it("a read_file result gets no type-specific action", async () => {
    await openTools();
    H.dotsOf(wrapperAt(1)).click();
    // Index 1 is the run_command RESULT: no attachments, no Explain
    // (Explain lives on the call wrapper) — branch only.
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

  // -- Explain ---------------------------------------------------------------

  it("a run_command call wrapper offers Explain; other tools do not", async () => {
    await openTools();
    // The run_command call wrapper (index 0) carries Explain.
    H.dotsOf(wrapperAt(0)).click();
    expect(H.menuLabels()).toEqual(["Branch from here", "Explain"]);
    // The read_image call wrapper (index 2) carries none yet.
    H.dotsOf(wrapperAt(2)).click();
    expect(H.menuLabels()).toEqual(["Branch from here"]);
    // The read_file call wrapper (index 5) carries none.
    H.dotsOf(wrapperAt(5)).click();
    expect(H.menuLabels()).toEqual(["Branch from here"]);
  });

  it("Explain posts the call id and renders the explanation readout", async () => {
    // The explain route is registered up front: installFetch matches
    // the FIRST matching route, so a route pushed after boot would sit
    // behind the default 404 fallthrough.
    await openTools();
    acc.fetchMock.calls.length = 0;
    H.dotsOf(wrapperAt(0)).click();
    const items = H.openMenu().querySelectorAll(".chat-message-menu-item");
    items[1].click();
    await flush();
    // The POST carried the call's tool_call_id.
    const post = acc.fetchMock.calls
      .filter((c) => c.url === "/api/chats/c1/explain-command");
    expect(post).toHaveLength(1);
    expect(JSON.parse(post[0].options.body)).toEqual({
      tool_call_id: "call_run",
    });
    // The readout landed under the call wrapper: label with the
    // command's context, body rendered as Markdown.
    const wrapper = wrapperAt(0);
    const readout = wrapper.nextSibling;
    expect(readout.hasClass("chat-message-explanation")).toBeTruthy();
    expect(readout.dataset.explanationOf).toBe("call_run");
    expect(readout.querySelector(".chat-message-explanation-label").textContent)
      .toBe("Explaining ls -la");
    expect(readout.querySelector(".chat-message-explanation-body").innerHTML)
      .toContain("Lists the directory contents.");
  });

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
    H.dotsOf(wrapperAt(0)).click();
    const items = H.openMenu().querySelectorAll(".chat-message-menu-item");
    items[1].click();
    await flush();
    // No readout rendered: the transcript holds the six message
    // wrappers only (a readout would be a seventh child; the closed
    // menu is detached, so it never shows in the live children).
    expect(Array.from(acc.dom.getElementById("chat-messages").children))
      .toHaveLength(6);
    expect(acc.toastTexts).toContain("model is down");
    const errorCard = Array.from(acc.toastCards)
      .find((c) => c.hasClass("error"));
    expect(errorCard).toBeTruthy();
  });

  it("the explanation is ephemeral: gone on chat re-open", async () => {
    await openTools();
    H.dotsOf(wrapperAt(0)).click();
    H.openMenu().querySelectorAll(".chat-message-menu-item")[1].click();
    await flush();
    expect(wrapperAt(0).nextSibling.hasClass("chat-message-explanation"))
      .toBeTruthy();
    // A full re-render rebuilds the thread from the stored messages:
    // the readout is DOM only, so it does not survive.
    await acc.chat.refresh();
    acc.dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(wrapperAt(0).nextSibling.hasClass("chat-message-explanation"))
      .toBeFalsy();
  });
});

run();
