"use strict";

// Non-live view-mode paging for the chat sidebar: the server-side page
// bookkeeping (fetch-first-page / append-next-page on scroll), the
// transient bottom sentinel row, and the title-search box (debounced),
// extracted from chat-archive-list.js. ONE module instance per chat
// status (archive, do later): the paging state, generation guard and
// stashed live catalogue are PER INSTANCE, so two statuses never share
// a fetch generation or a stash. The scroll-append pattern follows
// runs.js / window-list.js "append" mode: a rAF-throttled scroll
// handler, NOT an IntersectionObserver sentinel (the test fake DOM
// lacks one).

// Rows per page (matches the server's ARCHIVED_PAGE_DEFAULT /
// DO_LATER_PAGE_DEFAULT).
const STATUS_LIST_PAGE_LIMIT = 50;
// How close to the bottom of the list (px) the scroll position must
// get before the next page is fetched. Mirrors RUNS_APPEND_MARGIN_PX
// (runs.js) / EVENTS_PREPEND_MARGIN_PX (events-view.js).
const STATUS_LIST_APPEND_MARGIN_PX = 600;
// The title-search input debounce (ms): one refetch per typing pause.
const STATUS_LIST_SEARCH_DEBOUNCE_MS = 250;

// createChatStatusListModule(deps) — one instance per non-live status.
//   status    — the chat status the instance lists ("do_later" /
//               "archived"); drives the listing API call and the
//               per-status search strip ids.
//   viewMode  — a getter fn returning the shell's current view mode
//               (the shared state object's viewMode field: "live" or
//               one of the non-live statuses).
//   el        — the chat module's element map. searchInput/searchRow/
//               chatList are RESOLVED LAZILY per status id
//               (chat-list-search-<status>, chat-list-search-<status>-
//               input): the partial carries one strip per status, so
//               the two instances never touch the same nodes.
//   state     — the chat module's state object, passed by reference.
//   api       — the chat API client.
//   render    — the shell's keyed render entry point both modes share.
//   onPromotedChat — the shell's promotion apply (chatId, record,
//               message): the local-apply path when a chat leaves the
//               non-live status for live (the send path, or another
//               tab's status event).
function createChatStatusListModule(deps) {
  const { status, viewMode, el, state, api, render, onPromotedChat,
          schedule } = deps;

  // -- per-status DOM ids and API calls --------------------------------------

  const searchRowId = "chat-list-search-" + status;
  const searchInputId = "chat-list-search-" + status + "-input";

  function searchInput() { return el[searchInputId]; }
  function searchRow() { return el[searchRowId]; }

  function listPage(params) {
    if (status === "do_later") return api.listDoLaterChats(params);
    return api.listArchivedChats(params);
  }

  // -- the live stash ---------------------------------------------------------

  // The live catalogue's array reference, stashed while this status's
  // view is on. The status fetch REPLACES state.chats (the shared field
  // the list renders through); exiting must restore the live list
  // first, or the status rows would render under "Chats". Refreshes
  // landing while the view is on are routed here through absorbLive()
  // — contents replaced IN PLACE so the reference the exit path
  // restores stays the one being updated — so the stash is never a
  // refresh behind and leaving the view always shows the current live
  // rows.
  let liveChats = null;

  // -- paging state ---------------------------------------------------------

  const paging = {
    offset: 0,      // rows already loaded (the next page's offset)
    loading: false, // in-flight guard: one fetch at a time
    done: false,    // the last page came back short: no more rows
    title: "",      // the title filter ("" = unfiltered)
  };

  // Fetch generation: bumped on every paging reset (re-enter, search).
  // A fetch that started under an older generation is stale — its
  // rows belong to the superseded filter/page set and are dropped
  // without touching the shared paging bookkeeping.
  let generation = 0;

  // Enter this status's view: stash the live catalogue and load a
  // FRESH first page — re-entering resets paging (simpler than keeping
  // the previous pages, and the view mode is a browsing detour, not a
  // continuation).
  async function enter() {
    if (liveChats === null) liveChats = state.chats;
    // The filter resets with the pages: an old search from a previous
    // visit does not silently narrow the fresh first page.
    const input = searchInput();
    if (input) input.value = "";
    resetPaging();
    attachScroll();
    await loadPage(0, true);
  }

  // Leave this status's view: restore the live catalogue, drop the
  // status fetch, and detach the scroll listener (a non-live view owns
  // no scroll behavior in live mode). Callers re-render as needed.
  function exit() {
    // Bump the generation so an in-flight page fetch is stale and
    // dropped on arrival: appending its rows now would concatenate
    // status rows onto the restored live catalogue.
    generation += 1;
    if (liveChats !== null) {
      state.chats = liveChats;
      liveChats = null;
    }
    detachScroll();
    removeSentinel();
  }

  // -- stash updates while the view is on ------------------------------------

  // Replace the stashed live catalogue's CONTENTS in place (the array
  // reference is what exit() restores, so reassigning it here would
  // leave the exit path rendering the rows the refresh replaced).
  // Returns false when this instance holds no stash (its view is off
  // or was never entered), so the caller can fall back to its live
  // path.
  function absorbLive(rows) {
    if (liveChats === null) return false;
    liveChats.length = 0;
    for (const row of rows) liveChats.push(row);
    return true;
  }

  // Drop one chat id from the stashed live catalogue, in place. A
  // status-change event for this status's chat uses it while the view
  // is on: the chat left the live catalogue, so it must not reappear
  // when the mode ends. The view's own row leaves through the shell's
  // drop path (state.chats holds the status rows). Returns whether a
  // row went.
  function dropStashedLive(chatId) {
    if (liveChats === null) return false;
    const index = liveChats.findIndex((c) => c.id === chatId);
    if (index === -1) return false;
    liveChats.splice(index, 1);
    return true;
  }

  // Insert one chat record into the stashed live catalogue, in place
  // (sorted, so the stash stays in display order). The promotion
  // direction's twin of dropStashedLive while the view is on: the chat
  // returned to live, so it must already be in the stash when the mode
  // ends — the mode exit restores it as-is. Idempotent by chat id.
  // Returns whether this instance holds a stash.
  function insertStashedLive(record) {
    if (liveChats === null) return false;
    const index = liveChats.findIndex((c) => c.id === record.id);
    if (index === -1) liveChats.push(record);
    else liveChats[index] = record;
    sortChats(liveChats);
    return true;
  }

  function resetPaging() {
    generation += 1;
    paging.offset = 0;
    paging.loading = false;
    paging.done = false;
    paging.title = "";
  }

  // -- page fetching ---------------------------------------------------------

  // Fetch one page of the status's chats. `replace` swaps the list
  // with the page's rows (the first page and every search result); an
  // append keeps the loaded rows and adds the page's — the server's
  // updated-DESC order is authoritative, so pages are NEVER re-sorted
  // locally (no sortChats over status rows). A short page (fewer rows
  // than the limit) marks paging done: scrolling further stops
  // fetching.
  async function loadPage(offset, replace) {
    if (paging.loading) return;
    paging.loading = true;
    const gen = generation;
    if (!replace) showSentinel();
    // Drop the sentinel on any early exit so a superseded fetch never
    // leaves one stranded in the list.
    const dropSentinel = () => { if (!replace) removeSentinel(); };
    try {
      const data = await listPage({
        limit: STATUS_LIST_PAGE_LIMIT,
        offset: offset,
        title: paging.title || undefined,
      });
      if (gen !== generation) { dropSentinel(); return; }
      const rows = data.chats || [];
      if (replace) {
        state.chats = rows;
        paging.offset = rows.length;
      } else {
        state.chats = state.chats.concat(rows);
        paging.offset += rows.length;
      }
      paging.done = rows.length < STATUS_LIST_PAGE_LIMIT;
    } catch (err) {
      // Keep the loaded rows: a failed page leaves the list as it is.
      toast(err.message, "error");
    }
    if (gen !== generation) { dropSentinel(); return; }
    paging.loading = false;
    if (!replace) removeSentinel();
    render();
  }

  // -- infinite scroll -------------------------------------------------------

  // The throttle: a scroll burst runs the check at most once per frame.
  // The listener is armed while this view is on and detached on exit;
  // the in-flight and done guards live in maybeLoadMore.
  // Scheduling is injected (deps.schedule, wired to rAF by chat.js):
  // the shared scroll-guard seam, because the keyed renderer pools the
  // list's children — a render landing inside the same burst swaps
  // row nodes, and the test DOM's fresh scrollHeight (0) would then
  // mask the near-bottom position a real browser keeps across the
  // render. The synchronous test scheduler makes the burst observable.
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
    if (el.chatList.scrollHeight - el.chatList.scrollTop
        - el.chatList.clientHeight > STATUS_LIST_APPEND_MARGIN_PX) return;
    loadPage(paging.offset, false);
  }

  function attachScroll() {
    if (attached) return;
    attached = true;
    el.chatList.addEventListener("scroll", onScroll);
  }

  function detachScroll() {
    if (!attached) return;
    attached = false;
    el.chatList.removeEventListener("scroll", onScroll);
  }

  // -- sentinel row ------------------------------------------------------------

  // The transient "Loading more..." row at the BOTTOM of the list,
  // shown while a page append is in flight and removed when it
  // completes (the run-sentinel pattern from runs.js). The keyed
  // renderer treats the list's children as its own pool, so a render
  // landing mid-fetch may drop the sentinel early — acceptable: the
  // next scroll re-arms the append and a new fetch re-shows it.
  function showSentinel() {
    if (el.chatList.querySelector("li.chat-status-sentinel")) return;
    const row = h("li", {
      class: "chat-status-sentinel",
      text: "Loading more...",
    });
    el.chatList.appendChild(row);
  }

  function removeSentinel() {
    const row = el.chatList.querySelector("li.chat-status-sentinel");
    if (row && row.parentNode) row.parentNode.removeChild(row);
  }

  // -- title search -------------------------------------------------------------

  // The debounced search: typing pauses STATUS_LIST_SEARCH_DEBOUNCE_MS,
  // then page 1 refetches with the title filter and REPLACES the list.
  // An empty box clears the filter.
  let searchTimer = null;

  function onSearchInput() {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      search();
    }, STATUS_LIST_SEARCH_DEBOUNCE_MS);
  }

  function search() {
    const input = searchInput() || {};
    const title = (input.value || "").trim();
    if (title === paging.title) return;
    // resetPaging clears the filter field first, so the new title is
    // set after the reset (which bumps the fetch generation).
    resetPaging();
    paging.title = title;
    loadPage(0, true);
  }

  function wireSearch() {
    const input = searchInput();
    if (input) input.addEventListener("input", onSearchInput);
  }

  return { enter, exit, absorbLive, dropStashedLive,
           insertStashedLive, wireSearch, searchInput, searchRow };
}
