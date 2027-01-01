"use strict";

// Row flyout tests for the chat sidebar's status machinery: the flyout
// opens on the three-dots click and on a row right-click (contextmenu),
// dismisses on Escape/outside click,
// carries the Do later + Archive + Delete actions from the live list,
// the status actions' optimistic applies (POST + row drop + no
// confirmation), and Delete's confirmed path (confirm dialogue +
// DELETE + local drop, the header Delete's machinery).
// The view-mode machinery around it (toggles, row shapes, promotions,
// status-event propagation) is covered in chat-status-views.test.js;
// the paging machinery in chat-status-list-paging.test.js.

const { describe, it, expect, flush, run, FakeElement } = require("./harness.js");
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

  // The confirm dialogue's internals (its shadow root): the overlay,
  // the message element, and the OK / Cancel buttons.
  function confirmParts() {
    const root = H.confirmDialog.shadowRoot;
    return {
      overlay: root.querySelector(".modal-overlay"),
      message: root.getElementById("confirm-message"),
      ok: root.querySelector(".modal-ok"),
      cancel: root.querySelector(".modal-cancel"),
    };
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

  // Right-click an element: dispatch a cancelable contextmenu event
  // (bubbling like a real browser) and return the event so the test
  // can assert the native context menu was suppressed.
  function contextmenu(el) {
    const event = { type: "contextmenu", defaultPrevented: false,
                    preventDefault() { this.defaultPrevented = true; } };
    el.dispatchEvent(event);
    return event;
  }

  // -- the row flyout menu ---------------------------------------------------

  it("the three-dots click opens the flyout with Do later, Archive and Delete", async () => {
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
    expect(optionLabels()).toEqual(["Do later", "Archive", "Delete"]);
  });

  it("a right-click on the row opens the same flyout the button opens", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
    const event = contextmenu(li);
    await flush();
    // The native context menu is suppressed.
    expect(event.defaultPrevented).toBe(true);
    // Same menu, same option labels as the three-dots path.
    const menu = panel().querySelector(".chat-row-menu");
    expect(menu).toBeTruthy();
    expect(optionLabels()).toEqual(["Do later", "Archive", "Delete"]);
  });

  it("a right-click on the item button area opens the flyout too", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    // Right-clicking the item button bubbles to the row's listener:
    // the whole row area is the right-click surface.
    contextmenu(li.children[0]);
    await flush();
    expect(panel().querySelector(".chat-row-menu")).toBeTruthy();
    expect(optionLabels()).toEqual(["Do later", "Archive", "Delete"]);
  });

  it("right-clicking a second row closes the first menu and opens the second", async () => {
    await setup();
    const items = dom.getElementById("chat-list").children;
    contextmenu(items[0]);
    await flush();
    expect(optionLabels()).toEqual(["Do later", "Archive", "Delete"]);
    expect(panel().querySelectorAll(".chat-row-menu")).toHaveLength(1);
    contextmenu(items[1]);
    await flush();
    // Exactly one menu open, rebuilt for the newly right-clicked row.
    expect(panel().querySelectorAll(".chat-row-menu")).toHaveLength(1);
    expect(optionLabels()).toEqual(["Do later", "Archive", "Delete"]);
  });

  it("a right-click on a do-later view row offers the restore actions", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/do-later?limit=50&offset=0",
        body: H.doLaterPage },
    ]);
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    const li = dom.getElementById("chat-list").children[0];
    const event = contextmenu(li);
    await flush();
    expect(event.defaultPrevented).toBe(true);
    expect(optionLabels()).toEqual(["Restore to live", "Archive", "Delete"]);
  });

  it("a right-click on an archived view row offers only Delete", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: H.archivedPage },
    ]);
    dom.getElementById("btn-toggle-archive").click();
    await H.drain();
    const li = dom.getElementById("chat-list").children[0];
    const event = contextmenu(li);
    await flush();
    expect(event.defaultPrevented).toBe(true);
    expect(optionLabels()).toEqual(["Delete"]);
  });

  // -- viewport-bottom flip --------------------------------------------------

  it("a row near the viewport bottom flips the menu above its anchor", async () => {
    await setup();
    // Simulate layout: the shim window has no innerHeight and the fake
    // DOM has no rects, so the flip's guards would skip it. Give the
    // context window a viewport height, the panel a rect at the origin,
    // and the anchor a rect whose below placement passes the viewport
    // bottom (the real bug the flip fixes).
    const win = H.ctx.window;
    const savedHeight = win.innerHeight;
    win.innerHeight = 400;
    const host = panel();
    // The right-click anchor is the row <li> itself (chat-list.js
    // anchors the right-click flyout to the row), not the panel's
    // first child (the header).
    const anchor = host.querySelector(".item-list").children[0];
    const savedRect = FakeElement.prototype.getBoundingClientRect;
    FakeElement.prototype.getBoundingClientRect = function () {
      if (this === host) return { left: 0, top: 0, width: 320, height: 900 };
      if (this === anchor) {
        return { left: 0, top: 620, right: 320, bottom: 644, width: 320 };
      }
      // Any other element (the menu): the shim's stand-in for real
      // layout — a 120px-tall panel seated by its inline top.
      const top = parseFloat(this.style.top) || 0;
      return { left: 0, top, right: 140, bottom: top + 120,
               width: 140, height: 120 };
    };
    try {
      contextmenu(anchor);
      await flush();
      const menu = panel().querySelector(".chat-row-menu");
      expect(menu).toBeTruthy();
      // The below placement (top 648, bottom 768) passes the viewport
      // bottom (400): the menu flips above the anchor — top 620 (the
      // anchor's top) - 120 (menu height) - 4 (gap) = 496, so its
      // bottom (616) sits above the anchor's top (620).
      expect(menu.style.top).toBe("496px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = savedRect;
      win.innerHeight = savedHeight;
    }
  });

  it("a row with room below keeps the menu under its anchor", async () => {
    await setup();
    // Same fake layout, but the anchor sits high enough that the
    // below placement fits: the default seating is untouched.
    const win = H.ctx.window;
    const savedHeight = win.innerHeight;
    win.innerHeight = 400;
    const host = panel();
    const anchor = host.querySelector(".item-list").children[0];
    const savedRect = FakeElement.prototype.getBoundingClientRect;
    FakeElement.prototype.getBoundingClientRect = function () {
      if (this === host) return { left: 0, top: 0, width: 320, height: 900 };
      if (this === anchor) {
        return { left: 0, top: 100, right: 320, bottom: 124, width: 320 };
      }
      const top = parseFloat(this.style.top) || 0;
      return { left: 0, top, right: 140, bottom: top + 120,
               width: 140, height: 120 };
    };
    try {
      contextmenu(anchor);
      await flush();
      const menu = panel().querySelector(".chat-row-menu");
      expect(menu).toBeTruthy();
      // Below placement: anchor bottom 124 + the 4px gap = 128, and
      // the menu's bottom (248) stays within the viewport.
      expect(menu.style.top).toBe("128px");
    } finally {
      FakeElement.prototype.getBoundingClientRect = savedRect;
      win.innerHeight = savedHeight;
    }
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

  // -- the Delete action (confirmed, same path as the header Delete) ----------

  it("Delete from the flyout opens the confirm dialogue naming the chat", async () => {
    await setup();
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    const labels = optionLabels();
    panel().querySelectorAll(".chat-row-menu-item")[labels.length - 1].click();
    await flush();
    // Delete is the last item and confirms before any API call.
    expect(labels[labels.length - 1]).toBe("Delete");
    const parts = confirmParts();
    expect(parts.overlay.hidden).toBeFalsy();
    expect(parts.message.textContent)
      .toContain("Delete this chat?\n\"First\" will be removed permanently.");
    expect(callsOf("DELETE", "/api/chats/c1")).toHaveLength(0);
  });

  it("cancelling the confirm leaves the row and the selection intact", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
    ]);
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    dom.getElementById("chat-list").children[0].children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[2].click();
    await flush();
    confirmParts().cancel.click();
    await H.drain();
    // No DELETE went out; the row and the open chat survived.
    expect(callsOf("DELETE", "/api/chats/c1")).toHaveLength(0);
    expect(H.rowIds()).toEqual(["c1", "c2"]);
    expect(chat.state.selected).toBe("c1");
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  });

  it("confirming Delete POSTs, drops the row, and keeps the other chat open", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      // A minimal c2 record: this test only opens c2 (the deleted
      // chat is c1), so its messages list is empty.
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", created: 300, updated: 400,
                messages: [] } },
      { method: "DELETE", url: "/api/chats/c1", body: {} },
    ]);
    // Open c2 (so the deleted chat is NOT the selected one), then
    // delete c1 from its row flyout.
    dom.getElementById("chat-list").children[1].children[0].click();
    await flush();
    dom.getElementById("chat-list").children[0].children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[2].click();
    await flush();
    confirmParts().ok.click();
    await H.drain();
    expect(callsOf("DELETE", "/api/chats/c1")).toHaveLength(1);
    expect(H.rowIds()).toEqual(["c2"]);
    // The menu closed and the open chat (c2) is untouched.
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
    expect(chat.state.selected).toBe("c2");
  });

  it("deleting the selected chat closes its stream and resets the panels", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "DELETE", url: "/api/chats/c1", body: {} },
    ]);
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    dom.getElementById("chat-list").children[0].children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[2].click();
    await flush();
    confirmParts().ok.click();
    await H.drain();
    expect(callsOf("DELETE", "/api/chats/c1")).toHaveLength(1);
    expect(H.rowIds()).toEqual(["c2"]);
    // The selected chat went with it: no lingering stream, panels reset.
    expect(chat.state.selected).toBe(null);
    expect(streamStub.closedKeys).toContain("chat:c1");
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
  });
});

run();
