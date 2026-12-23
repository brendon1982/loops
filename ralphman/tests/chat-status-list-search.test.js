"use strict";

// Sentinel-row, title-search, refresh, and exit tests for the status
// list (chat-status-list.js), split out of the former
// chat-status-list.test.js by area: the bottom sentinel row lifecycle,
// the debounced title search (both statuses), refresh while a status
// view is on, and scroll-listener detach on exit.

const { describe, it, expect, run } = require("./harness.js");
const H = require("./chat-status-test-helpers.js");
const { CHAT_C1, chatsFixture, fullPage } = H;

describe("Chat status list: sentinel, title search, exit", () => {
  let setup = H.setup;
  let dom, chat, fetchMock;
  const _setup = setup;
  setup = async (routes) => {
    await _setup(routes);
    dom = H.dom; chat = H.chat; fetchMock = H.fetchMock;
  };

  const { pageRow, shortPage } = H;
  const { drain, tick, rowIds, statusCalls, enterStatus, scrollNearBottom,
          sentinel, searchInput } = H;

  // -- sentinel row -------------------------------------------------------------

  it("the sentinel row appears during an append load and is removed after", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 3) : fullPage(0) },
    ]);
    await enterStatus("archived");
    expect(sentinel()).toBe(null);
    scrollNearBottom();
    // The synchronous scroll scheduler fired the append fetch DURING
    // the dispatch, so the mid-flight state is visible right now —
    // before any await lets the fake fetch's microtask resolve.
    const list = dom.getElementById("chat-list");
    expect(list.querySelectorAll("li.chat-status-sentinel")).toHaveLength(1);
    expect(sentinel().textContent).toBe("Loading more...");
    const kids = [...list.children];
    expect(kids[kids.length - 1]).toBe(sentinel());
    // After completion: the rows landed and the sentinel is gone.
    await drain();
    expect(list.querySelectorAll("li.chat-status-sentinel")).toHaveLength(0);
  });

  it("a superseded fetch (search mid-append) leaves no stranded sentinel", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    await enterStatus("archived");
    scrollNearBottom();
    // The synchronous scroll scheduler fired the append fetch during
    // the dispatch: it is still in flight here (no await yet).
    expect(sentinel()).toBeTruthy();
    // A search resets the generation and refetches page 1 (replace).
    searchInput("archived").value = "Chat 1";
    searchInput("archived").dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300)); // debounce
    await drain();
    // The stale append's sentinel was dropped and the list replaced.
    expect(sentinel()).toBe(null);
    expect(chat.state.chats).toHaveLength(50);
    expect(statusCalls("archived")[2].url)
      .toBe("/api/chats/archived?limit=50&offset=0&title=Chat%201");
  });

  // -- title search ---------------------------------------------------------------

  it("typing in the search box debounces one refetch with the title param", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("title=") !== -1
          ? { chats: [pageRow("a2", "Alpha two", 300)],
              limit: 50, offset: 0 }
          : fullPage(0) },
    ]);
    await enterStatus("archived");
    const input = searchInput("archived");
    // Typing burst: each keystroke resets the debounce, so only the
    // pause produces one refetch.
    input.value = "A";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 100));
    input.value = "Al";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 100));
    input.value = "Alpha";
    input.dispatchEvent({ type: "input" });
    expect(statusCalls("archived")).toHaveLength(1); // still debounced
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(statusCalls("archived")).toHaveLength(2);
    expect(statusCalls("archived")[1].url)
      .toBe("/api/chats/archived?limit=50&offset=0&title=Alpha");
    // The result REPLACED the paged list.
    expect(rowIds()).toEqual(["a2"]);
  });

  it("the do-later search refetches the do-later route with the title", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/do-later/,
        body: (url) => url.indexOf("title=") !== -1
          ? { chats: [pageRow("d2", "Deferred two", 300)],
              limit: 50, offset: 0 }
          : fullPage(0) },
    ]);
    await enterStatus("do_later");
    const input = searchInput("do_later");
    input.value = "Deferred";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(statusCalls("do-later")).toHaveLength(2);
    expect(statusCalls("do-later")[1].url)
      .toBe("/api/chats/do-later?limit=50&offset=0&title=Deferred");
    expect(rowIds()).toEqual(["d2"]);
  });

  it("an empty search box clears the filter and restores the full list", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("title=") !== -1
          ? { chats: [pageRow("a2", "Alpha two", 300)],
              limit: 50, offset: 0 }
          : fullPage(0) },
    ]);
    await enterStatus("archived");
    const input = searchInput("archived");
    input.value = "Alpha";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(rowIds()).toEqual(["a2"]);
    // Clearing the box: the filter drops and page 1 refetches.
    input.value = "";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(statusCalls("archived")).toHaveLength(3);
    expect(statusCalls("archived")[2].url)
      .toBe("/api/chats/archived?limit=50&offset=0");
    expect(rowIds()).toHaveLength(50);
    // Paging is fresh after the search reset: the next append uses
    // offset 50 again (the search result's offset did not stick).
    scrollNearBottom();
    await tick();
    await drain();
    expect(statusCalls("archived")[3].url)
      .toBe("/api/chats/archived?limit=50&offset=50");
  });

  it("re-searching the same title does not refetch", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    await enterStatus("archived");
    const input = searchInput("archived");
    input.value = "Alpha";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(statusCalls("archived")).toHaveLength(2);
    // Same title again: no-op, no third fetch.
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(statusCalls("archived")).toHaveLength(2);
  });

  it("each status view's search row is visible only in its own view", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/do-later/, body: fullPage(0) },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    const doLaterRow = dom.getElementById("chat-list-search-do_later");
    const archivedRow = dom.getElementById("chat-list-search-archived");
    expect(doLaterRow.hidden).toBeTruthy();
    expect(archivedRow.hidden).toBeTruthy();
    dom.getElementById("btn-toggle-do-later").click();
    await drain();
    expect(doLaterRow.hidden).toBeFalsy();
    expect(archivedRow.hidden).toBeTruthy();
    // The input carries an accessible name via the sr-only label.
    const label = doLaterRow.querySelector("label");
    expect(label).toBeTruthy();
    expect(label.getAttribute("for")).toBe("chat-list-search-do_later-input");
    // Flipping to the other status view swaps the strips (the first
    // view's exit restored the live list).
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(doLaterRow.hidden).toBeTruthy();
    expect(archivedRow.hidden).toBeFalsy();
  });

  // -- refresh while a view is on -------------------------------------------------

  it("a refresh during archive mode leaves the status view and the live stash alone", async () => {
    // The catalogue a refresh brings back: one chat gone, one new. The
    // route body is a function because the mock matches the FIRST route
    // only: the initial fetch and the refresh both hit this one, and
    // each response must be its own fresh array (the client stores the
    // fetched array by reference).
    const refreshed = [
      { id: "c2", title: "Second", created: 300, updated: 400, position: 2 },
      { id: "c3", title: "Third", created: 500, updated: 600, position: 3 },
    ];
    let liveCalls = 0;
    await setup([
      { method: "GET", url: "/api/chats", body: () => {
        liveCalls += 1;
        return { chats: liveCalls === 1 ? chatsFixture() : refreshed.map((c) => ({ ...c })) };
      } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
      { method: "GET", url: "/api/chats/p0",
        body: { id: "p0", title: "Chat 0", created: 100, updated: 9000,
                messages: [] } },
    ]);
    await enterStatus("archived");
    expect(rowIds()).toHaveLength(50);
    // The reachable path: the user opens a status chat, the turn is
    // still running when they flip to the status view, and its terminal
    // event calls refresh() while the status listing is showing.
    dom.getElementById("chat-list").children[0].children[0].click();
    await drain();
    expect(chat.state.selected).toBe("p0");
    await chat.refresh();
    // The catalogue fetch happened: the refresh's GET /api/chats is the
    // second one the page made.
    expect(liveCalls).toBe(2);
    expect(fetchMock.calls.filter((c) => c.url === "/api/chats"))
      .toHaveLength(2);
    // The status listing is untouched: no live rows rendered under
    // the status heading, and the selection survives.
    expect(rowIds()).toHaveLength(50);
    expect(rowIds()[0]).toBe("p0");
    expect(chat.state.selected).toBe("p0");
    // The live rows the refresh fetched went into the stash: leaving
    // the view shows exactly those, not the pre-refresh catalogue.
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c3"]);
    expect(rowIds()).toEqual(["c2", "c3"]);
    // The exit's own render repainted the header for the live list.
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
  });

  // -- exit -----------------------------------------------------------------------

  it("leaving a status view restores the live list and detaches the scroll listener", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    const list = dom.getElementById("chat-list");
    const toggle = dom.getElementById("btn-toggle-archive");
    toggle.click();
    await drain();
    expect((list.listeners.scroll || []).length).toBe(1);
    toggle.click();
    await drain();
    // The live catalogue is back and the scroll listener is detached.
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(list.listeners.scroll || []).toHaveLength(0);
    expect(sentinel()).toBe(null);
    // A scroll event in live mode fetches nothing.
    scrollNearBottom();
    await tick();
    await drain();
    expect(statusCalls("archived")).toHaveLength(1);
  });
});

run();
