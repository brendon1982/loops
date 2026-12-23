"use strict";

// Tests for the archive list's server-side paging (static/js/chat-archive-list.js):
// the first page on entering archive mode, the scroll-append with its
// in-flight guard and bottom sentinel row, the done state on a short
// page, the debounced title search, and the scroll-listener detach on
// exit. The view-mode machinery around it (toggle, rows, flyout) is
// covered in chat-archive.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { CHAT_C1, chatsFixture } = require("./chat-test-helpers.js");

describe("Chat archive list: paging, infinite scroll, title search", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors (chat-test-helpers.js): read inside each test,
  // not at import time, so they track the current boot.
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, chat = acc.chat;
  let fetchMock = acc.fetchMock;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    dom = acc.dom; chat = acc.chat;
    fetchMock = acc.fetchMock;
    return p;
  };

  // Archived row factories: the server's updated-DESC order is
  // authoritative — the client must append pages, never re-sort.
  function archivedRow(id, title, updated) {
    return { id, title, created: 100, updated, position: 1, archived: 1 };
  }
  // A full page (the page limit is 50): ids p0..p49, newest first.
  function fullPage(offset) {
    const chats = [];
    for (let i = 0; i < 50; i++) {
      const index = offset + i;
      chats.push(archivedRow("p" + index, "Chat " + index, 9000 - index));
    }
    return { chats, limit: 50, offset };
  }
  // A short page: fewer rows than the limit marks paging done.
  function shortPage(offset, count) {
    const chats = [];
    for (let i = 0; i < count; i++) {
      const index = offset + i;
      chats.push(archivedRow("p" + index, "Chat " + index, 9000 - index));
    }
    return { chats, limit: 50, offset };
  }

  // Drain the promise chain behind an async handler (several microtask
  // turns: fetch resolution, render, header paint).
  async function drain() {
    for (let i = 0; i < 8; i++) await flush();
  }

  // One timer tick: the vm context's requestAnimationFrame is a
  // setTimeout stand-in, so each rAF callback needs one real tick.
  function tick() {
    return new Promise((resolve) => setTimeout(resolve, 0));
  }

  function archivedCalls() {
    return fetchMock.calls.filter((c) => c.url.indexOf("/api/chats/archived") === 0);
  }

  // Enter archive mode: the route pattern is a RegExp because the
  // harness matches the FULL url including the module's query string;
  // body functions may inspect the url to pick the page. The click
  // here, drain here.
  async function enterArchive() {
    dom.getElementById("btn-toggle-archive").click();
    await drain();
  }

  // A scroll near the bottom of the list: inside the 600px append
  // margin (scrollHeight - scrollTop - clientHeight = 500 <= 600).
  // The fake DOM does not lay rows out, so the layout numbers are
  // re-applied right before the dispatch: a render inside the same
  // burst (the keyed renderer resets scrollHeight on row swaps) would
  // otherwise mask the near-bottom position.
  //
  // The harness's scroll scheduler is synchronous, so the scroll
  // handler runs the append check (and fires the fetch) DURING the
  // dispatch; the fake fetch resolves on a microtask, so the append
  // completes within the first await after the call. Tests observe
  // the in-flight sentinel by inspecting the DOM synchronously right
  // after this returns (before any await).
  function scrollNearBottom() {
    const list = dom.getElementById("chat-list");
    list.clientHeight = 100;
    list.scrollHeight = 4000;
    list.scrollTop = 3400;
    list.dispatchEvent({ type: "scroll" });
  }

  // The rendered row ids, in order. children is an HTMLCollection
  // (browser-faithful), so spread it before filtering.
  function rowIds() {
    return [...dom.getElementById("chat-list").children]
      .filter((li) => li.dataset.chatId)
      .map((li) => li.dataset.chatId);
  }

  function sentinel() {
    return dom.getElementById("chat-list").querySelector("li.chat-archive-sentinel");
  }

  // -- first page on entering --------------------------------------------------

  it("entering archive mode fetches the first page and replaces the list", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 3) : fullPage(0) },
    ]);
    // Live mode first: the catalogue is the client-side one.
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
    await enterArchive();
    expect(archivedCalls()).toHaveLength(1);
    expect(archivedCalls()[0].url).toBe("/api/chats/archived?limit=50&offset=0");
    // The archive rows REPLACED the list — no live rows leaked in.
    const ids = rowIds();
    expect(ids).toHaveLength(50);
    expect(ids[0]).toBe("p0");
    expect(ids[49]).toBe("p49");
    expect(chat.state.chats.map((c) => c.id)).toEqual(ids);
  });

  it("re-entering archive mode resets paging to a fresh first page", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 2) : fullPage(0) },
    ]);
    const toggle = dom.getElementById("btn-toggle-archive");
    toggle.click();
    await drain();
    scrollNearBottom();
    await tick();
    await drain();
    expect(archivedCalls()).toHaveLength(2);
    toggle.click(); // exit
    await drain();
    toggle.click(); // re-enter
    await drain();
    // A fresh first page only: the previous visit's pages are dropped.
    expect(archivedCalls()).toHaveLength(3);
    expect(archivedCalls()[2].url).toBe("/api/chats/archived?limit=50&offset=0");
    expect(rowIds()).toHaveLength(50);
  });

  // -- scroll append ------------------------------------------------------------

  it("scrolling near the bottom appends the next page after the loaded rows", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 3) : fullPage(0) },
    ]);
    await enterArchive();
    scrollNearBottom();
    await tick();
    await drain();
    expect(archivedCalls()).toHaveLength(2);
    expect(archivedCalls()[1].url).toBe("/api/chats/archived?limit=50&offset=50");
    // Append, not replace: the first page's rows keep their positions
    // and the second page extends the tail (server order is authoritative).
    const ids = rowIds();
    expect(ids).toHaveLength(53);
    expect(ids[0]).toBe("p0");
    expect(ids[49]).toBe("p49");
    expect(ids[50]).toBe("p50");
    expect(ids[52]).toBe("p52");
  });

  it("scrolling outside the append margin does not fetch", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    await enterArchive();
    const list = dom.getElementById("chat-list");
    list.clientHeight = 100;
    list.scrollHeight = 4000;
    // At the top: 4000 - 0 - 100 = 3900 > 600, outside the margin.
    list.scrollTop = 0;
    list.dispatchEvent({ type: "scroll" });
    await tick();
    await drain();
    expect(archivedCalls()).toHaveLength(1);
  });

  it("the in-flight guard keeps a scroll burst to one fetch", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 2) : fullPage(0) },
    ]);
    await enterArchive();
    // A burst of scroll events before the fetch resolves: the rAF
    // throttle collapses them to one check, and the loading guard
    // would block a second fetch even if the check ran twice.
    scrollNearBottom();
    scrollNearBottom();
    scrollNearBottom();
    await tick();
    await drain();
    expect(archivedCalls()).toHaveLength(2);
    expect(rowIds()).toHaveLength(52);
  });

  it("a short page marks paging done and further scrolls stop fetching", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 3) : fullPage(0) },
    ]);
    await enterArchive();
    scrollNearBottom();
    await tick();
    await drain();
    expect(rowIds()).toHaveLength(53);
    // History exhausted: the done state disarms the trigger.
    scrollNearBottom();
    await tick();
    await drain();
    expect(archivedCalls()).toHaveLength(2);
    expect(rowIds()).toHaveLength(53);
  });

  // -- sentinel row -------------------------------------------------------------

  it("the sentinel row appears during an append load and is removed after", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 3) : fullPage(0) },
    ]);
    await enterArchive();
    expect(sentinel()).toBe(null);
    scrollNearBottom();
    // The synchronous scroll scheduler fired the append fetch DURING
    // the dispatch, so the mid-flight state is visible right now —
    // before any await lets the fake fetch's microtask resolve.
    const list = dom.getElementById("chat-list");
    expect(list.querySelectorAll("li.chat-archive-sentinel")).toHaveLength(1);
    expect(sentinel().textContent).toBe("Loading more...");
    const kids = [...list.children];
    expect(kids[kids.length - 1]).toBe(sentinel());
    // After completion: the rows landed and the sentinel is gone.
    await drain();
    expect(list.querySelectorAll("li.chat-archive-sentinel")).toHaveLength(0);
  });

  it("a superseded fetch (search mid-append) leaves no stranded sentinel", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    await enterArchive();
    scrollNearBottom();
    // The synchronous scroll scheduler fired the append fetch during
    // the dispatch: it is still in flight here (no await yet).
    expect(sentinel()).toBeTruthy();
    // A search resets the generation and refetches page 1 (replace).
    dom.getElementById("chat-archive-search-input").value = "Chat 1";
    dom.getElementById("chat-archive-search-input").dispatchEvent(
      { type: "input" });
    await new Promise((r) => setTimeout(r, 300)); // debounce
    await drain();
    // The stale append's sentinel was dropped and the list replaced.
    expect(sentinel()).toBe(null);
    expect(chat.state.chats).toHaveLength(50);
    expect(archivedCalls()[2].url)
      .toBe("/api/chats/archived?limit=50&offset=0&title=Chat%201");
  });

  // -- title search ---------------------------------------------------------------

  it("typing in the search box debounces one refetch with the title param", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("title=") !== -1
          ? { chats: [archivedRow("a2", "Alpha two", 300)],
              limit: 50, offset: 0 }
          : fullPage(0) },
    ]);
    await enterArchive();
    const input = dom.getElementById("chat-archive-search-input");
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
    expect(archivedCalls()).toHaveLength(1); // still debounced
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(archivedCalls()).toHaveLength(2);
    expect(archivedCalls()[1].url)
      .toBe("/api/chats/archived?limit=50&offset=0&title=Alpha");
    // The result REPLACED the paged list.
    expect(rowIds()).toEqual(["a2"]);
  });

  it("an empty search box clears the filter and restores the full list", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("title=") !== -1
          ? { chats: [archivedRow("a2", "Alpha two", 300)],
              limit: 50, offset: 0 }
          : fullPage(0) },
    ]);
    await enterArchive();
    const input = dom.getElementById("chat-archive-search-input");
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
    expect(archivedCalls()).toHaveLength(3);
    expect(archivedCalls()[2].url).toBe("/api/chats/archived?limit=50&offset=0");
    expect(rowIds()).toHaveLength(50);
    // Paging is fresh after the search reset: the next append uses
    // offset 50 again (the search result's offset did not stick).
    scrollNearBottom();
    await tick();
    await drain();
    expect(archivedCalls()[3].url).toBe("/api/chats/archived?limit=50&offset=50");
  });

  it("re-searching the same title does not refetch", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    await enterArchive();
    const input = dom.getElementById("chat-archive-search-input");
    input.value = "Alpha";
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(archivedCalls()).toHaveLength(2);
    // Same title again: no-op, no third fetch.
    input.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 300));
    await drain();
    expect(archivedCalls()).toHaveLength(2);
  });

  it("the search row is visible only in archive mode", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/, body: fullPage(0) },
    ]);
    const row = dom.getElementById("chat-archive-search");
    expect(row.hidden).toBeTruthy();
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(row.hidden).toBeFalsy();
    // The input carries an accessible name via the sr-only label.
    const label = row.querySelector("label");
    expect(label).toBeTruthy();
    expect(label.getAttribute("for")).toBe("chat-archive-search-input");
  });

  // -- refresh while the mode is on ---------------------------------------------

  it("a refresh during archive mode leaves the archive view and the live stash alone", async () => {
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
    await enterArchive();
    expect(rowIds()).toHaveLength(50);
    // The reachable path: the user opens an archived chat, the turn is
    // still running when they flip to the archive view, and its terminal
    // event calls refresh() while the archive listing is showing.
    dom.getElementById("chat-list").children[0].children[0].click();
    await drain();
    expect(chat.state.selected).toBe("p0");
    await chat.refresh();
    // The catalogue fetch happened: the refresh's GET /api/chats is the
    // second one the page made.
    expect(liveCalls).toBe(2);
    expect(fetchMock.calls.filter((c) => c.url === "/api/chats"))
      .toHaveLength(2);
    // The archive listing is untouched: no live rows rendered under
    // the archive heading, and the archived selection survives.
    expect(rowIds()).toHaveLength(50);
    expect(rowIds()[0]).toBe("p0");
    expect(chat.state.selected).toBe("p0");
    // The live rows the refresh fetched went into the stash: leaving
    // archive mode shows exactly those, not the pre-refresh catalogue.
    dom.getElementById("btn-toggle-archive").click();
    await drain();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c3"]);
    expect(rowIds()).toEqual(["c2", "c3"]);
    // The exit's own render repainted the header for the live list.
    expect(dom.getElementById("chat-list-heading").textContent).toBe("Chats");
  });

  // -- exit -----------------------------------------------------------------------

  it("leaving archive mode restores the live list and detaches the scroll listener", async () => {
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
    expect(archivedCalls()).toHaveLength(1);
  });
});

run();