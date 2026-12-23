"use strict";

// Row flyout tests for the chat sidebar's status machinery: the flyout
// opens on the three-dots click, dismisses on Escape/outside click,
// carries the Do later + Archive actions from the live list, and the
// actions' optimistic applies (POST + row drop + no confirmation).
// The view-mode machinery around it (toggles, row shapes, promotions,
// status-event propagation) is covered in chat-status-views.test.js;
// the paging machinery in chat-status-list-paging.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const H = require("./chat-status-test-helpers.js");

describe("Chat status views: the row flyout menu and its actions", () => {
  let setup = H.setup;
  // Per-boot accessors: read inside each test (not at import time) so
  // they track the current boot (see chat-status-test-helpers.js).
  let dom, chat, streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    dom = H.dom; chat = H.chat; streamStub = H.streamStub;
    return p;
  };

  // The sidebar panel (the flyout's host: chat-status.js appends the
  // open menu here, positioned relative to it).
  function panel() {
    return dom.getElementById("chat-list").parentNode;
  }

  // Fire the document-level click handlers directly: the harness's
  // element click() bubbles ancestors but never dispatches to the
  // document, so an outside click is simulated by invoking the doc
  // listeners the way a real document-level click would.
  function docClick(target) {
    for (const fn of dom.listeners.click || []) fn({ target });
  }

  function callsOf(method, url) {
    return H.fetchMock.calls.filter((c) => c.method === method
      && c.url === url);
  }

  // The open flyout's option labels, in order.
  function optionLabels() {
    const menu = panel().querySelector(".chat-row-menu");
    return [...menu.querySelectorAll(".chat-row-menu-item")]
      .map((el) => el.textContent);
  }

  // -- the row flyout menu ---------------------------------------------------

  it("the three-dots click opens the flyout with Do later and Archive", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    const menuButton = li.children[1];
    expect(menuButton.hasClass("chat-row-menu-button")).toBeTruthy();
    // Icon-only buttons carry the accessible label (set via
    // setAttribute — h()'s plain-property path cannot set the
    // hyphenated key).
    expect(menuButton.getAttribute("aria-label")).toBe("Chat actions");
    expect(menuButton.getAttribute("title")).toBe("Chat actions");
    // No menu open yet.
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
    menuButton.click();
    await flush();
    const menu = panel().querySelector(".chat-row-menu");
    expect(menu).toBeTruthy();
    expect(optionLabels()).toEqual(["Do later", "Archive"]);
  });

  it("the menu button click does not open the chat (no swallowed click)", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    // The stopPropagation on the trigger keeps the row's open path
    // from firing: no chat is selected and no chat fetch happened.
    expect(chat.state.selected).toBe(null);
    expect(callsOf("GET", "/api/chats/c1")).toHaveLength(0);
    // The flyout still opened.
    expect(panel().querySelector(".chat-row-menu")).toBeTruthy();
  });

  it("Escape closes the flyout", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    expect(panel().querySelector(".chat-row-menu")).toBeTruthy();
    // The harness keydown bubbles to the document, where the status
    // module's Escape listener lives.
    li.keydown("Escape");
    await flush();
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
  });

  it("a click outside the flyout closes it", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    expect(panel().querySelector(".chat-row-menu")).toBeTruthy();
    docClick(dom.getElementById("chat-empty"));
    await flush();
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
  });

  // -- the flyout actions -----------------------------------------------------

  it("Do later from the flyout POSTs, drops the row, and needs no confirm", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "POST", url: "/api/chats/c1/do-later", body: {} },
    ]);
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[0].click();
    await H.drain();
    // The optimistic apply: one POST, no confirmation dialogue
    // (a status change is non-destructive).
    expect(callsOf("POST", "/api/chats/c1/do-later")).toHaveLength(1);
    expect(dom.querySelector("confirm-dialog").shadowRoot
      .querySelector(".modal-overlay").hidden).toBeTruthy();
    // The row left the live list optimistically, the menu closed, and
    // the other row survives.
    expect(H.rowIds()).toEqual(["c2"]);
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
  });

  it("Archive from the flyout POSTs, drops the row, and needs no confirm", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "POST", url: "/api/chats/c1/archive", body: {} },
    ]);
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[1].click();
    await H.drain();
    expect(callsOf("POST", "/api/chats/c1/archive")).toHaveLength(1);
    expect(dom.querySelector("confirm-dialog").shadowRoot
      .querySelector(".modal-overlay").hidden).toBeTruthy();
    expect(H.rowIds()).toEqual(["c2"]);
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
  });

  it("archiving the selected chat deselects it and clears the thread", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "POST", url: "/api/chats/c1/archive", body: {} },
    ]);
    // Open c1, then archive it from the row flyout.
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    dom.getElementById("chat-list").children[0].children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[1].click();
    await H.drain();
    expect(chat.state.selected).toBe(null);
    // The thread cleared and the empty state returned.
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    // The archived chat's stream is closed so no EventSource lingers.
    expect(streamStub.closedKeys).toContain("chat:c1");
  });
});

run();
