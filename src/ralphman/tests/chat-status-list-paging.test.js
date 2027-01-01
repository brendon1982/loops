"use strict";

// Paging/infinite-scroll tests for the status list (chat-status-list.js,
// one instance per non-live status), split out of the former
// chat-status-list.test.js by area: the first page on entering a
// status view, scroll-append with its in-flight guard, and the done
// state on a short page. The paging machinery is shared between the
// do-later and archived views, so the full scenario set runs against
// the archived instance; do-later-specific coverage runs in the
// search/sentinel split file.

const { describe, it, expect, run } = require("./harness.js");
const H = require("./chat-status-test-helpers.js");
const { CHAT_C1, chatsFixture } = H;

describe("Chat status list: paging and infinite scroll", () => {
  let setup = H.setup;
  let dom, chat, fetchMock;
  const _setup = setup;
  setup = async (routes) => {
    await _setup(routes);
    dom = H.dom; chat = H.chat; fetchMock = H.fetchMock;
  };

  const { fullPage, shortPage } = H;
  const { drain, tick, rowIds, statusCalls, enterStatus, scrollNearBottom } = H;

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
    await enterStatus("archived");
    expect(statusCalls("archived")).toHaveLength(1);
    expect(statusCalls("archived")[0].url)
      .toBe("/api/chats/archived?limit=50&offset=0");
    // The status rows REPLACED the list — no live rows leaked in.
    const ids = rowIds();
    expect(ids).toHaveLength(50);
    expect(ids[0]).toBe("p0");
    expect(ids[49]).toBe("p49");
    expect(chat.state.chats.map((c) => c.id)).toEqual(ids);
  });

  it("entering do-later mode fetches its own route and page", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/do-later/, body: fullPage(0) },
    ]);
    await enterStatus("do_later");
    expect(statusCalls("do-later")).toHaveLength(1);
    expect(statusCalls("do-later")[0].url)
      .toBe("/api/chats/do-later?limit=50&offset=0");
    // The do-later route is per-status: no archived fetch happened.
    expect(statusCalls("archived")).toHaveLength(0);
    expect(rowIds()).toHaveLength(50);
    expect(chat.state.viewMode).toBe("do_later");
  });

  it("re-entering a status view resets paging to a fresh first page", async () => {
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
    expect(statusCalls("archived")).toHaveLength(2);
    toggle.click(); // exit
    await drain();
    toggle.click(); // re-enter
    await drain();
    // A fresh first page only: the previous visit's pages are dropped.
    expect(statusCalls("archived")).toHaveLength(3);
    expect(statusCalls("archived")[2].url)
      .toBe("/api/chats/archived?limit=50&offset=0");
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
    await enterStatus("archived");
    scrollNearBottom();
    await tick();
    await drain();
    expect(statusCalls("archived")).toHaveLength(2);
    expect(statusCalls("archived")[1].url)
      .toBe("/api/chats/archived?limit=50&offset=50");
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
    await enterStatus("archived");
    const list = dom.getElementById("chat-list");
    list.clientHeight = 100;
    list.scrollHeight = 4000;
    // At the top: 4000 - 0 - 100 = 3900 > 600, outside the margin.
    list.scrollTop = 0;
    list.dispatchEvent({ type: "scroll" });
    await tick();
    await drain();
    expect(statusCalls("archived")).toHaveLength(1);
  });

  it("the in-flight guard keeps a scroll burst to one fetch", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: /\/api\/chats\/archived/,
        body: (url) => url.indexOf("offset=50") !== -1
          ? shortPage(50, 2) : fullPage(0) },
    ]);
    await enterStatus("archived");
    // A burst of scroll events before the fetch resolves: the rAF
    // throttle collapses them to one check, and the loading guard
    // would block a second fetch even if the check ran twice.
    scrollNearBottom();
    scrollNearBottom();
    scrollNearBottom();
    await tick();
    await drain();
    expect(statusCalls("archived")).toHaveLength(2);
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
    await enterStatus("archived");
    scrollNearBottom();
    await tick();
    await drain();
    expect(rowIds()).toHaveLength(53);
    // History exhausted: the done state disarms the trigger.
    scrollNearBottom();
    await tick();
    await drain();
    expect(statusCalls("archived")).toHaveLength(2);
    expect(rowIds()).toHaveLength(53);
  });
});

run();
