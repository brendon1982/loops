"use strict";

// Archive-view listing machinery: the server-side page bookkeeping
// (fetch-first-page / append-next-page on scroll), the transient
// bottom sentinel row and the title-search box (debounced) for the
// board's archive mode. Mirrors chat-status-list.js (the chat sidebar's
// per-status paging) over the board's archived-feature listing:
// GET /api/board/features/archived, lean rows, updated-DESC order
// (never re-sorted locally).
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardArchiveListModule(deps)):
//   el         — the board.js element map (boardArchiveList is the
//                wrapping listing container; the search input is
//                resolved by DOM id, the partial owns it).
//   state      — the board.js state object (state.archiveFeatures is
//                the loaded listing), read by reference.
//   api        — the board API client (listArchivedFeatures /
//                archiveFeature / unarchiveFeature).
//   onRender   — the shell's render entry point: board.js renderBoard.
//   setMessage — the board's message line writer (text, severity).
//   schedule   — the rAF seam for the scroll-append throttle.
//   dropFromColumns — (featureId) => void: drops the feature from the
//                live board columns (board.js state.columns), the local
//                half of the unarchive/archive SSE apply.
// The page limit (50, matching the server default), the 600px append
// margin and the 250ms search debounce mirror chat-status-list.js.

const BOARD_ARCHIVE_PAGE_LIMIT = 50;
const BOARD_ARCHIVE_APPEND_MARGIN_PX = 600;
// The title-search input debounce (ms): one refetch per typing pause.
// Mirrors STATUS_LIST_SEARCH_DEBOUNCE_MS.
const BOARD_ARCHIVE_SEARCH_DEBOUNCE_MS = 250;

function createBoardArchiveListModule(deps) {
  const { el, state, api, onRender, setMessage, schedule, dropFromColumns } = deps;

  // -- paging state ---------------------------------------------------------

  const paging = {
    offset: 0,      // rows already loaded (the next page's offset)
    loading: false, // in-flight guard: one fetch at a time
    done: false,    // the last page came back short: no more rows
    title: "",      // the title filter ("" = unfiltered)
  };

  // Fetch generation: bumped on every paging reset (re-enter, search).
  // A fetch under an older generation is stale — its rows belong to
  // the superseded filter/page set and are dropped.
  let generation = 0;

  function resetPaging() {
    generation += 1;
    paging.offset = 0;
    paging.loading = false;
    paging.done = false;
    paging.title = "";
  }

  // Enter the archive view: load a FRESH first page (re-entering
  // resets paging; the view is a browsing detour) and clear the filter.
  async function enter() {
    const input = searchInput();
    if (input) input.value = "";
    resetPaging();
    attachScroll();
    await loadPage(0, true);
  }

  // Leave the archive view: drop the archive fetch and detach the
  // scroll listener. Callers re-render as needed.
  function exit() {
    // Bump the generation so an in-flight page fetch is stale and
    // dropped on arrival: appending its rows now would concatenate
    // archive rows onto the live board.
    generation += 1;
    detachScroll();
    removeSentinel();
  }

  // -- page fetching ---------------------------------------------------------

  // Fetch one page. `replace` swaps the listing with the page's rows
  // (first page, search results); an append keeps the loaded rows —
  // the server's updated-DESC order is authoritative, pages are never
  // re-sorted locally. A short page marks paging done.
  async function loadPage(offset, replace) {
    if (paging.loading) return;
    paging.loading = true;
    const gen = generation;
    if (!replace) showSentinel();
    // Drop the sentinel on any early exit so a superseded fetch never
    // leaves one stranded in the list.
    const dropSentinel = () => { if (!replace) removeSentinel(); };
    try {
      const data = await api.listArchivedFeatures({
        limit: BOARD_ARCHIVE_PAGE_LIMIT,
        offset: offset,
        title: paging.title || undefined,
      });
      if (gen !== generation) { dropSentinel(); return; }
      const rows = data.features || [];
      if (replace) {
        state.archiveFeatures = rows;
        paging.offset = rows.length;
      } else {
        state.archiveFeatures = state.archiveFeatures.concat(rows);
        paging.offset += rows.length;
      }
      paging.done = rows.length < BOARD_ARCHIVE_PAGE_LIMIT;
    } catch (err) {
      // Keep the loaded rows: a failed page leaves the list as it is.
      logClientError("board archive list", err);
      setMessage(err.message, "error");
    }
    if (gen !== generation) { dropSentinel(); return; }
    paging.loading = false;
    if (!replace) removeSentinel();
    onRender();
  }

  // -- infinite scroll -------------------------------------------------------

  // The throttle: a scroll burst runs the check at most once per frame
  // (deps.schedule, wired to rAF by board.js — the keyed renderer swaps
  // row nodes, and a fresh scrollHeight would otherwise mask the
  // near-bottom position). The in-flight/done guards are in
  // maybeLoadMore; the listener arms on enter, detaches on exit.
  let scrollPending = false;
  let attached = false;

  function onScroll() {
    if (scrollPending) return;
    scrollPending = true;
    schedule(() => {
      scrollPending = false;
      maybeLoadMore();
    });
  }

  function maybeLoadMore() {
    if (paging.loading || paging.done) return;
    if (el.boardArchiveList.scrollHeight - el.boardArchiveList.scrollTop
        - el.boardArchiveList.clientHeight
        > BOARD_ARCHIVE_APPEND_MARGIN_PX) return;
    loadPage(paging.offset, false);
  }

  function attachScroll() {
    if (attached) return;
    attached = true;
    el.boardArchiveList.addEventListener("scroll", onScroll);
  }

  function detachScroll() {
    if (!attached) return;
    attached = false;
    el.boardArchiveList.removeEventListener("scroll", onScroll);
  }

  // -- sentinel row ------------------------------------------------------------

  // The transient "Loading more..." row at the BOTTOM of the list,
  // shown while a page append is in flight. The keyed renderer treats
  // the list's children as its pool, so a render mid-fetch may drop it
  // early — acceptable: the next scroll re-arms the append.
  function showSentinel() {
    if (el.boardArchiveList.querySelector(".board-archive-sentinel")) return;
    const row = h("div", {
      class: "board-archive-sentinel",
      text: "Loading more...",
    });
    el.boardArchiveList.appendChild(row);
  }

  function removeSentinel() {
    const row = el.boardArchiveList.querySelector(".board-archive-sentinel");
    if (row && row.parentNode) row.parentNode.removeChild(row);
  }

  // -- title search -------------------------------------------------------------

  // The debounced search: after the typing pause, page 1 refetches
  // with the title filter and REPLACES the list; an empty box clears
  // the filter.
  let searchTimer = null;

  function onSearchInput() {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      search();
    }, BOARD_ARCHIVE_SEARCH_DEBOUNCE_MS);
  }

  function search() {
    const input = searchInput() || {};
    const title = (input.value || "").trim();
    if (title === paging.title) return;
    // resetPaging bumps the fetch generation first, so an in-flight
    // page append under the old filter is stale and dropped.
    resetPaging();
    paging.title = title;
    loadPage(0, true);
  }

  // -- local applies (the SSE-converged mutations) --------------------------------

  // Drop one feature id from the loaded archive listing, in place
  // (idempotent). Shared by the mutations below and the
  // feature_unarchived SSE handler in board-stream.js.
  function removeFeature(featureId) {
    const rows = state.archiveFeatures;
    const index = rows.findIndex((f) => f.id === featureId);
    if (index === -1) return;
    rows.splice(index, 1);
  }

  // Archive one feature: POST the archive endpoint. The server is
  // authoritative (the feature_archived SSE event drives the board
  // refresh); the local drops are the optimistic half of the same
  // apply — the card leaves the live columns immediately (so the column
  // clears without waiting on the SSE echo) and, when the archive
  // listing happens to be loaded, from it too (idempotent).
  async function archive(featureId) {
    try {
      await api.archiveFeature(featureId);
      setMessage("");
      if (dropFromColumns) dropFromColumns(featureId);
      removeFeature(featureId);
      onRender();
    } catch (err) {
      logClientError("board archive feature", err);
      setMessage(err.message, "error");
    }
  }

  // Unarchive one feature: POST the unarchive endpoint. Same
  // discipline: the SSE event refetches the live board (bringing the
  // feature back into its column); the optimistic half is the local
  // drop from the archive listing.
  async function unarchive(featureId) {
    try {
      await api.unarchiveFeature(featureId);
      setMessage("");
      removeFeature(featureId);
      onRender();
    } catch (err) {
      logClientError("board unarchive feature", err);
      setMessage(err.message, "error");
    }
  }

  // -- wiring -----------------------------------------------------------------

  // The partial owns the search strip (sr-only label + .input-field).
  function searchInput() {
    return byId("board-archive-search-input");
  }

  function wireSearch() {
    const input = searchInput();
    if (input) input.addEventListener("input", onSearchInput);
  }

  return { enter, exit, loadPage, search, wireSearch, removeFeature,
           archive, unarchive };
}
