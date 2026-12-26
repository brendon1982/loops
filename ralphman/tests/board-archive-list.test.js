"use strict";

// Paging/infinite-scroll tests for the board's archive listing
// (board-archive-list.js): the first page on entering the archive
// view, scroll-append with its in-flight guard and sentinel row, the
// done state on a short page, the debounced title search (page-1
// replace with the generation guard) and the paging reset on re-enter.
// Mirrors chat-status-list-paging.test.js over the board. The view
// flip itself is covered by board-archive.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, FEATURES, bootBoard } = require("./board-fixtures.js");

let dom, ctx, board, fetchMock, streamStub;

// Drain the promise chain behind a click/fetch (several microtask
// turns: the fetch resolve, the render, the paint).
async function drain() {
  for (let i = 0; i < 8; i++) await flush();
}

// One real timer tick: the vm context's requestAnimationFrame is a
// setTimeout(0) stand-in, so each scroll-throttle callback needs one.
function tick() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

// One page of `count` archived rows (the lean-row shape the endpoint
// returns: no goal payload).
function pageRows(offset, count) {
  const features = [];
  for (let i = 0; i < count; i++) {
    const index = offset + i;
    features.push(feature("p" + index, "archived", "Archived " + index,
      index + 1));
  }
  return { features, limit: 50, offset };
}

// Boot the board with the routes, refresh, and flip into the archive
// view (the toggle click + drain the flip's enter/loadPage chain).
async function enterArchive(routes) {
  ({ dom, ctx, board, fetchMock, streamStub } = bootBoard(routes));
  await board.refresh();
  dom.getElementById("btn-board-archive").click();
  await drain();
}

function archivedRoutes(pageBody) {
  return [
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: /\/api\/board\/features\/archived/,
      body: pageBody },
  ];
}

// The archived-listing fetches, in order (url keeps the paging params).
function archiveCalls() {
  return fetchMock.calls.filter(
    (c) => String(c.url).indexOf("/api/board/features/archived") === 0);
}

// The rendered card ids, in order (children is an HTMLCollection).
function rowIds() {
  return Array.from(dom.getElementById("board-archive-list").children)
    .filter((c) => c.dataset && c.dataset.featureId)
    .map((c) => c.dataset.featureId);
}

function sentinel() {
  return dom.getElementById("board-archive-list")
    .querySelector(".board-archive-sentinel");
}

// A scroll near the bottom of the list: inside the 600px append margin
// (scrollHeight - scrollTop - clientHeight = 500 <= 600). The fake DOM
// does not lay rows out, so the layout numbers are set right before
// the dispatch. The vm's scroll throttle schedules through
// requestAnimationFrame (a setTimeout(0) stand-in), so the append
// check — and the fetch it fires — run on the next tick: tests observe
// the in-flight state after one tick() and the settled state after a
// drain().
function scrollNearBottom() {
  const list = dom.getElementById("board-archive-list");
  list.clientHeight = 100;
  list.scrollHeight = 4000;
  list.scrollTop = 3400;
  list.dispatchEvent({ type: "scroll" });
}

// Wait out the 250ms search debounce (the vm runs REAL timers) plus
// the fetch/render drain.
function waitForDebounce() {
  return new Promise((resolve) => setTimeout(resolve, 300));
}

describe("board archive list: paging and infinite scroll", () => {
  // -- first page on entering --------------------------------------------------

  it("entering the archive view fetches the first page", async () => {
    await enterArchive(archivedRoutes(
      (url) => url.indexOf("offset=50") !== -1
        ? pageRows(50, 3) : pageRows(0, 50)));
    expect(archiveCalls()).toHaveLength(1);
    expect(archiveCalls()[0].url)
      .toBe("/api/board/features/archived?limit=50&offset=0");
    const ids = rowIds();
    expect(ids).toHaveLength(50);
    expect(ids[0]).toBe("p0");
    expect(ids[49]).toBe("p49");
  });

  it("the first page replaces the listing (no stale rows leak in)",
    async () => {
      await enterArchive(archivedRoutes(
        (url) => url.indexOf("offset=0") !== -1
          ? pageRows(0, 2) : pageRows(2, 2)));
      // Load a full set first, then re-enter with a smaller page: the
      // listing must show only the new page's rows.
      expect(rowIds()).toEqual(["p0", "p1"]);
      dom.getElementById("btn-board-archive").click(); // back to board
      await drain();
      dom.getElementById("btn-board-archive").click(); // into archive
      await drain();
      expect(rowIds()).toEqual(["p0", "p1"]);
    });

  // -- scroll append -----------------------------------------------------------

  it("scrolling near the bottom appends the next page", async () => {
    await enterArchive(archivedRoutes(
      (url) => url.indexOf("offset=50") !== -1
        ? pageRows(50, 3) : pageRows(0, 50)));
    scrollNearBottom();
    await tick();          // the rAF-throttled append check fires
    await drain();         // the fetch resolves, the render lands
    expect(archiveCalls()).toHaveLength(2);
    expect(archiveCalls()[1].url)
      .toBe("/api/board/features/archived?limit=50&offset=50");
    const ids = rowIds();
    expect(ids).toHaveLength(53); // appended, not replaced
    expect(ids[50]).toBe("p50");
    expect(ids[52]).toBe("p52");
    // The listing keeps the server order: never re-sorted locally.
    expect(ids[0]).toBe("p0");
  });

  it("the sentinel row shows while a page append is in flight",
    async () => {
      // The offset=50 fetch is gated: it resolves only when the test
      // releases it, so the mid-flight sentinel is observable.
      let releaseAppend = null;
      const gate = new Promise((resolve) => { releaseAppend = resolve; });
      await enterArchive(archivedRoutes((url) => {
        if (url.indexOf("offset=50") !== -1) {
          return gate.then(() => pageRows(50, 3));
        }
        return pageRows(0, 50);
      }));
      expect(sentinel()).toBeFalsy();
      scrollNearBottom();
      await tick(); // the throttled check fires and the fetch starts
      const list = dom.getElementById("board-archive-list");
      expect(sentinel()).toBeTruthy();
      expect(sentinel().textContent).toBe("Loading more...");
      expect(list.children[list.children.length - 1]).toBe(sentinel());
      // After completion: the rows landed and the sentinel is gone.
      releaseAppend();
      await drain();
      expect(sentinel()).toBeFalsy();
      expect(rowIds()).toHaveLength(53);
    });

  it("a short page marks paging done: further scrolls do not fetch",
    async () => {
      await enterArchive(archivedRoutes(pageRows(0, 3)));
      scrollNearBottom();
      await tick();
      await drain();
      // 3 rows < 50: paging is done, no next-page fetch happened.
      expect(archiveCalls()).toHaveLength(1);
      scrollNearBottom();
      await tick();
      await drain();
      expect(archiveCalls()).toHaveLength(1);
    });

  it("an in-flight append is not duplicated by a scroll burst",
    async () => {
      await enterArchive(archivedRoutes(
        (url) => url.indexOf("offset=50") !== -1
          ? pageRows(50, 3) : pageRows(0, 50)));
      // Three scrolls in one burst before the throttled check runs:
      // the scrollPending guard collapses them into one append check.
      scrollNearBottom();
      scrollNearBottom();
      scrollNearBottom();
      await tick();
      await drain();
      expect(archiveCalls()).toHaveLength(2);
      expect(rowIds()).toHaveLength(53);
    });

  // -- title search -------------------------------------------------------------

  it("the debounced search refetches page 1 with the title filter",
    async () => {
      await enterArchive(archivedRoutes(
        (url) => url.indexOf("offset=50") !== -1
          ? pageRows(50, 3) : pageRows(0, 50)));
      // Append a second page so the search's page-1 REPLACE is visible.
      scrollNearBottom();
      await tick();
      await drain();
      expect(rowIds()).toHaveLength(53);
      const input = dom.getElementById("board-archive-search-input");
      input.value = "login";
      input.dispatchEvent({ type: "input" });
      await waitForDebounce();
      await drain();
      const last = archiveCalls()[archiveCalls().length - 1];
      expect(last.url)
        .toBe("/api/board/features/archived?limit=50&offset=0"
          + "&title=login");
      // The result REPLACED the loaded pages.
      expect(rowIds()).toEqual(["p0", "p1", "p2", "p3", "p4", "p5",
        "p6", "p7", "p8", "p9", "p10", "p11", "p12", "p13", "p14",
        "p15", "p16", "p17", "p18", "p19", "p20", "p21", "p22", "p23",
        "p24", "p25", "p26", "p27", "p28", "p29", "p30", "p31", "p32",
        "p33", "p34", "p35", "p36", "p37", "p38", "p39", "p40", "p41",
        "p42", "p43", "p44", "p45", "p46", "p47", "p48", "p49"]);
    });

  it("a search reset drops an in-flight page append (generation guard)",
    async () => {
      // The offset=50 fetch resolves only after the search reset: its
      // rows belong to the superseded page set and must be dropped.
      let releaseAppend = null;
      const gate = new Promise((resolve) => { releaseAppend = resolve; });
      await enterArchive(archivedRoutes((url) => {
        if (url.indexOf("offset=50") !== -1) {
          // Block the append fetch until the test releases it.
          return gate.then(() => pageRows(50, 3));
        }
        return url.indexOf("title=login") !== -1
          ? pageRows(0, 1) : pageRows(0, 50);
      }));
      scrollNearBottom();
      await tick(); // the append fetch is now in flight (gated)
      const input = dom.getElementById("board-archive-search-input");
      input.value = "login";
      input.dispatchEvent({ type: "input" });
      await waitForDebounce();
      await drain(); // the search's page-1 fetch lands and renders
      releaseAppend(); // the stale append resolves now
      await drain();
      // The stale rows never landed: only the search result shows.
      expect(rowIds()).toEqual(["p0"]);
    });

  it("an unchanged search box does not refetch", async () => {
    await enterArchive(archivedRoutes(pageRows(0, 3)));
    const input = dom.getElementById("board-archive-search-input");
    input.value = "";
    input.dispatchEvent({ type: "input" });
    await waitForDebounce();
    await drain();
    expect(archiveCalls()).toHaveLength(1);
  });

  // -- re-enter resets paging ----------------------------------------------------

  it("re-entering the archive view resets paging and clears the filter",
    async () => {
      await enterArchive(archivedRoutes(
        (url) => url.indexOf("offset=50") !== -1
          ? pageRows(50, 3) : pageRows(0, 50)));
      scrollNearBottom();
      await tick();
      await drain();
      expect(rowIds()).toHaveLength(53);
      // Set a filter, then leave and re-enter: the listing is fresh.
      const input = dom.getElementById("board-archive-search-input");
      input.value = "login";
      input.dispatchEvent({ type: "input" });
      await waitForDebounce();
      await drain();
      expect(archiveCalls()[archiveCalls().length - 1].url)
        .toContain("&title=login");
      dom.getElementById("btn-board-archive").click(); // back to board
      await drain();
      dom.getElementById("btn-board-archive").click(); // into archive
      await drain();
      // A fresh unfiltered first page; the box is cleared.
      const last = archiveCalls()[archiveCalls().length - 1];
      expect(last.url)
        .toBe("/api/board/features/archived?limit=50&offset=0");
      expect(input.value).toBe("");
      expect(rowIds()).toHaveLength(50);
    });

  it("leaving the archive view detaches the scroll listener",
    async () => {
      await enterArchive(archivedRoutes(
        (url) => url.indexOf("offset=50") !== -1
          ? pageRows(50, 3) : pageRows(0, 50)));
      dom.getElementById("btn-board-archive").click(); // back to board
      await drain();
      // A scroll on the (now hidden) list must not page the archive.
      scrollNearBottom();
      await tick();
      await drain();
      expect(archiveCalls()).toHaveLength(1);
    });
});

run();