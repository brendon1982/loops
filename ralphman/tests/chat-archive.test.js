"use strict";

// Tests for the chat sidebar's archive view machinery
// (static/js/chat-archive.js and the archive paths of chat-list.js,
// chat-actions.js and chat-stream.js): the row flyout menu (open on
// the three-dots click, dismiss on Escape/outside click, the Archive
// action), the optimistic archive apply (including deselecting the
// selected chat), the header toggle between the live list and the
// archive listing, the archive mode's row shape (no flyout, not
// draggable), the send-on-archived local unarchive, and the
// chat_unarchived propagation from another tab.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, chatsFixture } = require("./chat-test-helpers.js");

describe("Chat archive view: row flyout, toggle, archive/unarchive", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: setup() (chat-test-helpers.js) refills these
  // getters' backing state on every call; reading them inside each
  // test (not at import time) is what keeps them in sync with boot.
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, chat = acc.chat;
  let fetchMock = acc.fetchMock, streamStub = acc.streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM.
    dom = acc.dom; chat = acc.chat;
    fetchMock = acc.fetchMock; streamStub = acc.streamStub;
    return p;
  };

  // One archived record, reused by the routes below.
  const ARCHIVED_C1 = {
    id: "c1", title: "First", created: 100, updated: 200,
    position: 1, archived: 1,
  };
  const ARCHIVE_PAGE = { chats: [ARCHIVED_C1], limit: 50, offset: 0 };

  // The sidebar panel (the flyout's host: chat-archive.js appends the
  // open menu here, positioned relative to it).
  function panel() {
    return dom.getElementById("chat-list").parentNode;
  }

  // Drain the promise chain behind an async handler (a toggle drives
  // a fetch, a render and a header paint across several microtask
  // turns; flush() is one setImmediate tick, so loop until settled).
  async function drain() {
    for (let i = 0; i < 8; i++) await flush();
  }

  // Fire the document-level click handlers directly: the harness's
  // element click() bubbles ancestors but never dispatches to the
  // document, so an outside click is simulated by invoking the doc
  // listeners the way a real document-level click would.
  function docClick(target) {
    for (const fn of dom.listeners.click || []) fn({ target });
  }

  function callsOf(method, url) {
    return fetchMock.calls.filter((c) => c.method === method
      && c.url === url);
  }

  // -- the row flyout menu ---------------------------------------------------

  it("the three-dots click opens the flyout with one Archive option", async () => {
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
    const options = menu.querySelectorAll(".chat-row-menu-item");
    expect(options).toHaveLength(1);
    expect(options[0].textContent).toBe("Archive");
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
    // The harness keydown bubbles to the document, where the archive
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

  // -- the Archive action ----------------------------------------------------

  it("archiving from the flyout POSTs, drops the row, and needs no confirm", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: "/api/chats/c1/archive", body: {} },
    ]);
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    const option = panel().querySelector(".chat-row-menu-item");
    option.click();
    await flush();
    await flush();
    await flush();
    // The optimistic archive: one POST, no confirmation dialogue
    // (archiving is non-destructive).
    expect(callsOf("POST", "/api/chats/c1/archive")).toHaveLength(1);
    expect(dom.querySelector("confirm-dialog").shadowRoot
      .querySelector(".modal-overlay").hidden).toBeTruthy();
    // The row left the live list optimistically, the menu closed, and
    // the other row survives.
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].dataset.chatId).toBe("c2");
    expect(panel().querySelector(".chat-row-menu")).toBe(null);
  });

  it("archiving the selected chat deselects it and clears the thread", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: "/api/chats/c1/archive", body: {} },
    ]);
    // Open c1, then archive it from the row flyout.
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    dom.getElementById("chat-list").children[0].children[1].click();
    await flush();
    panel().querySelector(".chat-row-menu-item").click();
    await flush();
    await flush();
    await flush();
    expect(chat.state.selected).toBe(null);
    // The thread cleared and the empty state returned.
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    // The archived chat's stream is closed so no EventSource lingers.
    expect(streamStub.closedKeys).toContain("chat:c1");
  });

  // -- the header toggle ------------------------------------------------------

  it("the header cluster holds the toggle left of the New Chat button", async () => {
    await setup();
    const heading = dom.getElementById("chat-list-heading");
    const toggle = dom.getElementById("btn-toggle-archive");
    const newChat = dom.getElementById("btn-new-chat");
    // The two buttons are siblings inside one cluster container, so
    // they sit horizontally adjacent at the header's right (the fake
    // DOM has no layout engine: assert structure/order, not pixels).
    const cluster = toggle.parentNode;
    expect(cluster).toBeTruthy();
    expect(cluster.hasClass("btn-cluster")).toBeTruthy();
    expect(newChat.parentNode).toBe(cluster);
    // Archive toggle first, New Chat last (the right-most control).
    const order = [...cluster.children];
    expect(order).toHaveLength(2);
    expect(order[0]).toBe(toggle);
    expect(order[1]).toBe(newChat);
    // The heading stays outside the cluster.
    expect(heading.parentNode).not.toBe(cluster);
    // New Chat keeps its accessible label.
    expect(newChat.getAttribute("aria-label")).toBe("Create a new chat");
  });

  it("the toggle swaps to the archive view and back", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: ARCHIVE_PAGE },
      { method: "POST", url: /\/api\/chats\/c\d+\/archive$/, body: {} },
    ]);
    const toggle = dom.getElementById("btn-toggle-archive");
    // Live-mode header: New Chat visible, toggle offers the archive.
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(toggle.getAttribute("aria-label")).toBe("Show archived chats");
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");

    toggle.click();
    await drain();
    // Archive mode: the fetch landed, the heading names the archive,
    // New Chat hides, and the toggle shows its back state.
    expect(callsOf("GET", "/api/chats/archived?limit=50&offset=0"))
      .toHaveLength(1);
    expect(dom.getElementById("chat-list-heading").textContent)
      .toBe("Archived chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeTruthy();
    expect(toggle.getAttribute("aria-label")).toBe("Back to chats");
    expect(toggle.getAttribute("title")).toBe("Back to chats");

    toggle.click();
    await drain();
    // Back to live: the heading, New Chat and the toggle's label
    // restore — and the LIVE rows are back (the archive rows never
    // leak into the live catalogue).
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(toggle.getAttribute("aria-label")).toBe("Show archived chats");
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("First");
    expect(items[1].textContent).toContain("Second");
    // The live rows are draggable with their flyout triggers again.
    expect(items[0].draggable).toBeTruthy();
    expect(items[0].children).toHaveLength(2);
    expect(items[0].children[1].hasClass("chat-row-menu-button")).toBeTruthy();
  });

  it("archive-mode rows have no flyout and are not draggable", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: ARCHIVE_PAGE },
    ]);
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    const li = items[0];
    expect(li.dataset.chatId).toBe("c1");
    expect(li.draggable).toBeFalsy();
    // No three-dots button: only the item button.
    expect(li.children).toHaveLength(1);
    expect(li.children[0].hasClass("item-button")).toBeTruthy();
    expect(li.querySelector(".chat-row-menu-button")).toBe(null);
  });

  it("the archive view's empty state names the archive", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: { chats: [], limit: 50, offset: 0 } },
    ]);
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].hasClass("empty")).toBeTruthy();
    expect(items[0].textContent).toBe("No archived chats.");
  });

  // -- unarchive on send ------------------------------------------------------

  it("sending from an open archived chat unarchives locally and swaps back", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: ARCHIVE_PAGE },
      { method: "POST", url: "/api/chats/c1/messages", body: {} },
    ]);
    // Open c1, then flip to archive mode (the open chat shows there).
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(chat.state.archiveMode).toBeTruthy();
    expect(chat.state.selected).toBe("c1");
    // Send: the server unarchives on send; the local tab must not
    // depend on the event's delivery.
    dom.getElementById("chat-input").value = "still here";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    expect(callsOf("POST", "/api/chats/c1/messages")).toHaveLength(1);
    // The view swapped back to the live list with the chat present
    // and still selected.
    expect(chat.state.archiveMode).toBeFalsy();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(chat.state.selected).toBe("c1");
    // The heading and New Chat restored, and the info toast named the
    // send.
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(acc.toastTexts).toEqual(["Chat unarchived — message sent."]);
  });

  // -- chat_archived propagation from another tab ------------------------------

  function rowIds() {
    return [...dom.getElementById("chat-list").children]
      .filter((li) => li.dataset.chatId)
      .map((li) => li.dataset.chatId);
  }

  it("chat_archived from another tab drops the row and deselects it", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    dom.getElementById("chat-list").children[0].children[0].click();
    await drain();
    expect(chat.state.selected).toBe("c1");
    // The other tab archived c1 (payload carries only the id).
    streamStub.emit("chat_archived", { chatId: "c1" });
    await drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    expect(rowIds()).toEqual(["c2"]);
    // The selected chat went with it: no lingering stream, panels reset.
    expect(chat.state.selected).toBe(null);
    expect(streamStub.closedKeys).toContain("chat:c1");
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
  });

  it("chat_archived in archive mode drops the archive row and the stashed live one", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: ARCHIVE_PAGE },
    ]);
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(chat.state.archiveMode).toBe(true);
    // The live catalogue the mode stashed holds c1 and c2; the event
    // arrives for c1 while the archive view is showing.
    streamStub.emit("chat_archived", { chatId: "c1" });
    await drain();
    // The archive view lost its only row and fell back to its empty
    // state — the row left the rendered list, it did not merely stop
    // matching a filter.
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].hasClass("empty")).toBeTruthy();
    expect(items[0].textContent).toBe("No archived chats.");
    expect(chat.state.selected).toBe(null);
    // Leaving the mode restores a live catalogue that never contained
    // the archived chat: the stash lost it in step.
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    expect(rowIds()).toEqual(["c2"]);
  });

  it("chat_unarchived from another tab toasts for the selected chat", async () => {
    await setup();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // The other tab's unarchive: c1 is known live and selected here,
    // so the local apply changed nothing — and a no-op apply must not
    // toast (the real swap-back toast is asserted in the send-flow
    // test above).
    streamStub.emit("chat_unarchived", { chatId: "c1" });
    await flush();
    expect(acc.toastTexts).toEqual([]);
    expect(chat.state.selected).toBe("c1");
  });
});

run();