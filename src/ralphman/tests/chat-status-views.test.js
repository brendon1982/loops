"use strict";

// View-mode tests for the chat sidebar's status machinery: the header
// cluster's three buttons, the do-later / archive toggles (heading +
// list swap and back), the non-live views' row shapes (no drag; every
// view keeps the flyout trigger — the archived view's flyout offers
// only Delete), the
// do-later view's Restore-to-live action, the empty states, the
// send-on-non-live local promotion, and the status-change propagation
// (chat_do_later / chat_archived / chat_undolater / chat_unarchived)
// from another tab — the promotion events insert the carried row in
// place (live mode, or the stashed live catalogue of a status view),
// the drop events keep the id-only drop discipline. The flyout menu
// mechanics are covered in
// chat-status-flyout.test.js; the paging machinery in
// chat-status-list-paging.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const H = require("./chat-status-test-helpers.js");

describe("Chat status views: toggles, row shapes, promotions", () => {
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

  function callsOf(method, url) {
    return H.fetchMock.calls.filter((c) => c.method === method
      && c.url === url);
  }

  // The sidebar panel (the flyout's host: chat-status.js appends the
  // open menu here).
  function panel() {
    return dom.getElementById("chat-list").parentNode;
  }

  // The open flyout's option labels, in order.
  function optionLabels() {
    const menu = panel().querySelector(".chat-row-menu");
    return [...menu.querySelectorAll(".chat-row-menu-item")]
      .map((el) => el.textContent);
  }

  // -- the header cluster -------------------------------------------------------

  it("the header cluster holds the two status toggles and New Chat last", async () => {
    await setup();
    const heading = dom.getElementById("chat-list-heading");
    const doLater = dom.getElementById("btn-toggle-do-later");
    const archive = dom.getElementById("btn-toggle-archive");
    const newChat = dom.getElementById("btn-new-chat");
    // The three buttons are siblings inside one cluster container, so
    // they sit horizontally adjacent at the header's right (the fake
    // DOM has no layout engine: assert structure/order, not pixels).
    const cluster = doLater.parentNode;
    expect(cluster).toBeTruthy();
    expect(cluster.hasClass("btn-cluster")).toBeTruthy();
    expect(archive.parentNode).toBe(cluster);
    expect(newChat.parentNode).toBe(cluster);
    // New Chat is the right-most control (the full source order —
    // Do Later left of Archive left of New Chat — is asserted
    // structurally in chat-sidebar-css.test.js).
    const order = [...cluster.children];
    expect(order[order.length - 1]).toBe(newChat);
    // The heading stays outside the cluster.
    expect(heading.parentNode).not.toBe(cluster);
    // New Chat keeps its accessible label.
    expect(newChat.getAttribute("aria-label")).toBe("Create a new chat");
  });

  it("the do-later toggle swaps to the Do Later view and back", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/do-later?limit=50&offset=0",
        body: H.doLaterPage },
    ]);
    const toggle = dom.getElementById("btn-toggle-do-later");
    const other = dom.getElementById("btn-toggle-archive");
    // Live-mode header: New Chat visible, both toggles offer their view.
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(toggle.getAttribute("aria-label")).toBe("Show do-later chats");
    expect(other.getAttribute("aria-label")).toBe("Show archived chats");
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");

    toggle.click();
    await H.drain();
    // Do Later mode: the fetch landed, the heading names the view,
    // New Chat hides, and the toggle shows its back state.
    expect(callsOf("GET", "/api/chats/do-later?limit=50&offset=0"))
      .toHaveLength(1);
    expect(dom.getElementById("chat-list-heading").textContent)
      .toBe("Do Later");
    expect(dom.getElementById("btn-new-chat").hidden).toBeTruthy();
    expect(toggle.getAttribute("aria-label")).toBe("Back to chats");
    expect(toggle.getAttribute("title")).toBe("Back to chats");
    // Exactly ONE header button is visible in the non-live view: the
    // back button. The other toggle hides (no cross-view navigation;
    // the only route between non-live views is back to live first).
    expect(other.hidden).toBeTruthy();
    const visibleButtons = [toggle, other,
      dom.getElementById("btn-new-chat")].filter((b) => !b.hidden);
    expect(visibleButtons).toHaveLength(1);
    expect(visibleButtons[0]).toBe(toggle);

    toggle.click();
    await H.drain();
    // Back to live: the heading, New Chat and the toggle's label
    // restore — and the LIVE rows are back (the status rows never
    // leak into the live catalogue).
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(toggle.getAttribute("aria-label")).toBe("Show do-later chats");
    // All three buttons are visible again, and the other toggle
    // offers its view once more.
    expect(other.hidden).toBeFalsy();
    expect(other.getAttribute("aria-label")).toBe("Show archived chats");
    expect(H.rowIds()).toEqual(["c1", "c2"]);
    // The live rows are draggable with their flyout triggers again.
    const li = dom.getElementById("chat-list").children[0];
    expect(li.draggable).toBeTruthy();
    expect(li.children).toHaveLength(2);
    expect(li.children[1].hasClass("chat-row-menu-button")).toBeTruthy();
  });

  it("the archive toggle swaps to the archive view and back", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: H.archivedPage },
    ]);
    const toggle = dom.getElementById("btn-toggle-archive");
    toggle.click();
    await H.drain();
    expect(callsOf("GET", "/api/chats/archived?limit=50&offset=0"))
      .toHaveLength(1);
    expect(dom.getElementById("chat-list-heading").textContent)
      .toBe("Archived chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeTruthy();
    expect(toggle.getAttribute("aria-label")).toBe("Back to chats");
    // Exactly ONE header button is visible in the non-live view: the
    // back button; the other toggle and New Chat hide.
    const other = dom.getElementById("btn-toggle-do-later");
    expect(other.hidden).toBeTruthy();
    const visibleButtons = [toggle, other,
      dom.getElementById("btn-new-chat")].filter((b) => !b.hidden);
    expect(visibleButtons).toHaveLength(1);
    expect(visibleButtons[0]).toBe(toggle);

    toggle.click();
    await H.drain();
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(toggle.getAttribute("aria-label")).toBe("Show archived chats");
    // All three buttons are visible again in live mode.
    expect(other.hidden).toBeFalsy();
    expect(H.rowIds()).toEqual(["c1", "c2"]);
  });

  // -- the non-live views' row shapes -------------------------------------------

  it("do-later view rows are not draggable but keep the flyout", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/do-later?limit=50&offset=0",
        body: H.doLaterPage },
    ]);
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    const li = items[0];
    expect(li.dataset.chatId).toBe("c1");
    expect(li.draggable).toBeFalsy();
    // The flyout trigger is present (the do-later view's rows offer
    // the restore action) alongside the item button.
    expect(li.children).toHaveLength(2);
    expect(li.children[0].hasClass("item-button")).toBeTruthy();
    expect(li.children[1].hasClass("chat-row-menu-button")).toBeTruthy();
  });

  it("archived-mode rows keep the flyout trigger (Delete-only menu) and are not draggable", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: H.archivedPage },
    ]);
    dom.getElementById("btn-toggle-archive").click();
    await H.drain();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    const li = items[0];
    expect(li.dataset.chatId).toBe("c1");
    expect(li.draggable).toBeFalsy();
    // The three-dots trigger is present alongside the item button
    // (the archived view's rows were trigger-less before this product
    // change), and its flyout offers exactly one action: Delete.
    expect(li.children).toHaveLength(2);
    expect(li.children[0].hasClass("item-button")).toBeTruthy();
    expect(li.children[1].hasClass("chat-row-menu-button")).toBeTruthy();
    li.children[1].click();
    await flush();
    expect(optionLabels()).toEqual(["Delete"]);
  });

  it("a do-later view row's flyout offers Restore to live (first item) and exits the view", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "POST", url: "/api/chats/c1/do-later", body: {} },
      { method: "GET", url: "/api/chats/do-later?limit=50&offset=0",
        body: H.doLaterPage },
      { method: "POST", url: "/api/chats/c1/undolater", body: {} },
    ]);
    // Move c1 to do-later from the flyout first (it leaves the live
    // catalogue), then open the Do Later view.
    const li = dom.getElementById("chat-list").children[0];
    li.children[1].click();
    await flush();
    panel().querySelectorAll(".chat-row-menu-item")[0].click();
    await H.drain();
    expect(H.rowIds()).toEqual(["c2"]);
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    expect(H.rowIds()).toEqual(["c1"]);
    // The row's flyout offers the restore action first, then Archive
    // and the destructive Delete (last).
    dom.getElementById("chat-list").children[0].children[1].click();
    await flush();
    expect(optionLabels())
      .toEqual(["Restore to live", "Archive", "Delete"]);
    panel().querySelectorAll(".chat-row-menu-item")[0].click();
    await H.drain();
    // The POST landed and the view exited: the live list (restored
    // from the stash) shows c1 back in place — the restore inserted
    // the row the tab rendered, no catalogue refetch issued.
    expect(callsOf("POST", "/api/chats/c1/undolater")).toHaveLength(1);
    expect(chat.state.viewMode).toBe("live");
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(H.rowIds()).toEqual(["c1", "c2"]);
    const listGets = H.fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("the non-live views' empty states name the view", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/do-later?limit=50&offset=0",
        body: { chats: [], limit: 50, offset: 0 } },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: { chats: [], limit: 50, offset: 0 } },
    ]);
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    let items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].hasClass("empty")).toBeTruthy();
    expect(items[0].textContent).toBe("No do-later chats.");
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    dom.getElementById("btn-toggle-archive").click();
    await H.drain();
    items = dom.getElementById("chat-list").children;
    expect(items[0].textContent).toBe("No archived chats.");
  });

  // -- promotion on send ---------------------------------------------------------

  it("sending from an open do-later chat promotes locally and swaps back", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/do-later?limit=50&offset=0",
        body: H.doLaterPage },
      { method: "POST", url: "/api/chats/c1/messages", body: {} },
    ]);
    // Open the Do Later view first (the fetch renders its row), then
    // open the chat from there.
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    expect(chat.state.viewMode).toBe("do_later");
    dom.getElementById("chat-list").children[0].children[0].click();
    await H.drain();
    expect(chat.state.selected).toBe("c1");
    // Send: the server promotes on send; the local tab must not
    // depend on the event's delivery.
    dom.getElementById("chat-input").value = "later is now";
    dom.getElementById("btn-send-chat").click();
    await H.drain();
    expect(callsOf("POST", "/api/chats/c1/messages")).toHaveLength(1);
    // The view swapped back to the live list with the chat present
    // and still selected.
    expect(chat.state.viewMode).toBe("live");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(chat.state.selected).toBe("c1");
    // The heading and New Chat restored, and the info toast named
    // the send.
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(H.toastTexts)
      .toEqual(["Chat restored to the live list — message sent."]);
  });

  it("sending from an open archived chat unarchives locally and swaps back", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: "/api/chats/archived?limit=50&offset=0",
        body: H.archivedPage },
      { method: "POST", url: "/api/chats/c1/messages", body: {} },
    ]);
    // Enter archive mode first (the fetch renders its row), then open
    // the chat from there.
    dom.getElementById("btn-toggle-archive").click();
    await H.drain();
    expect(chat.state.viewMode).toBe("archived");
    dom.getElementById("chat-list").children[0].children[0].click();
    await H.drain();
    expect(chat.state.selected).toBe("c1");
    dom.getElementById("chat-input").value = "still here";
    dom.getElementById("btn-send-chat").click();
    await H.drain();
    expect(callsOf("POST", "/api/chats/c1/messages")).toHaveLength(1);
    expect(chat.state.viewMode).toBe("live");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(chat.state.selected).toBe("c1");
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
    expect(dom.getElementById("btn-new-chat").hidden).toBeFalsy();
    expect(H.toastTexts).toEqual(["Chat unarchived — message sent."]);
  });

  // -- status-event propagation from another tab -----------------------------------

  it("chat_do_later from another tab drops the row and deselects it", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
    ]);
    dom.getElementById("chat-list").children[0].children[0].click();
    await H.drain();
    expect(chat.state.selected).toBe("c1");
    // The other tab do-latered c1 (payload carries only the id).
    streamStub.emit("chat_do_later", { chatId: "c1" });
    await H.drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    expect(H.rowIds()).toEqual(["c2"]);
    // The selected chat went with it: no lingering stream, panels reset.
    expect(chat.state.selected).toBe(null);
    expect(streamStub.closedKeys).toContain("chat:c1");
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
  });

  it("chat_archived from another tab drops the row and deselects it", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
    ]);
    dom.getElementById("chat-list").children[0].children[0].click();
    await H.drain();
    expect(chat.state.selected).toBe("c1");
    // The other tab archived c1 (payload carries only the id).
    streamStub.emit("chat_archived", { chatId: "c1" });
    await H.drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    expect(H.rowIds()).toEqual(["c2"]);
    expect(chat.state.selected).toBe(null);
    expect(streamStub.closedKeys).toContain("chat:c1");
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
  });

  it("chat_archived in the do-later view drops the view row and the stashed live one", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/do-later/,
        body: H.doLaterPage },
    ]);
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    expect(chat.state.viewMode).toBe("do_later");
    // The live catalogue the view stashed holds c1 and c2; the event
    // arrives for c1 while the do-later view is showing.
    streamStub.emit("chat_archived", { chatId: "c1" });
    await H.drain();
    // The view lost its only row and fell back to its empty state —
    // the row left the rendered list, it did not merely stop matching
    // a filter.
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].hasClass("empty")).toBeTruthy();
    expect(items[0].textContent).toBe("No do-later chats.");
    expect(chat.state.selected).toBe(null);
    // Leaving the view restores a live catalogue that never contained
    // the moved chat: the stash lost it in step.
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    expect(H.rowIds()).toEqual(["c2"]);
  });

  it("chat_undolater in the do-later view drops the view row and toasts", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: H.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: H.CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/do-later/,
        body: H.doLaterPage },
    ]);
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    // The other tab restored c1: this tab shows it in the do-later
    // view, so the apply drops the view row and toasts. The event's
    // record also lands in the stashed live catalogue, so the row is
    // there when the view ends (no refetch in between).
    streamStub.emit("chat_undolater",
      { chatId: "c1", title: "First", position: 1 });
    await H.drain();
    expect(H.toastTexts).toEqual(["Chat restored to the live list"]);
    const items = dom.getElementById("chat-list").children;
    expect(items[0].hasClass("empty")).toBeTruthy();
    // Leaving the view shows the stash WITH c1 back in place.
    dom.getElementById("btn-toggle-do-later").click();
    await H.drain();
    expect(H.rowIds()).toEqual(["c1", "c2"]);
    const listGets = H.fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("chat_undolater in live mode inserts the row in place without a refetch", async () => {
    await setup();
    // Another tab restored a chat this tab never held: the event
    // carries the row trio, so it inserts in position order — no
    // catalogue refetch, no toast beyond the promotion notice.
    streamStub.emit("chat_undolater",
      { chatId: "c0", title: "Zeroth", position: 0.5 });
    expect(H.rowIds()).toEqual(["c0", "c1", "c2"]);
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c0", "c1", "c2"]);
    const listGets = H.fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("chat_unarchived in live mode inserts the row in place without a refetch", async () => {
    await setup();
    // The archived twin of the undolater insert: same record-driven
    // in-place insert, same no-refetch discipline.
    streamStub.emit("chat_unarchived",
      { chatId: "c0", title: "Zeroth", position: 0.5 });
    expect(H.rowIds()).toEqual(["c0", "c1", "c2"]);
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c0", "c1", "c2"]);
    const listGets = H.fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("chat_undolater for a known live chat applies silently (no-op, no toast)", async () => {
    await setup();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // The other tab's undolater: c1 is known live and selected here,
    // so the local apply changed nothing — and a no-op apply must not
    // toast (the real promotion toasts are asserted above). The
    // payload carries the row trio; a duplicate apply stays silent.
    streamStub.emit("chat_undolater",
      { chatId: "c1", title: "First", position: 1 });
    await flush();
    expect(H.toastTexts).toEqual([]);
    expect(chat.state.selected).toBe("c1");
    // Same for chat_unarchived (the archived twin of the event).
    streamStub.emit("chat_unarchived",
      { chatId: "c1", title: "First", position: 1 });
    await flush();
    expect(H.toastTexts).toEqual([]);
    expect(chat.state.selected).toBe("c1");
  });
});

run();
