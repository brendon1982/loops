"use strict";

// Archive-list paging for the chat sidebar's archive view: the
// server-side page bookkeeping (fetch-first-page / append-next-page on
// scroll), the transient bottom sentinel row, and the title-search box
// (debounced), extracted from chat-archive.js so both stay under the
// file-size guardrail. The scroll-append pattern follows runs.js /
// window-list.js "append" mode: a rAF-throttled scroll handler, NOT an
// IntersectionObserver sentinel (the test fake DOM lacks one).

// Rows per page (matches the server's ARCHIVED_PAGE_DEFAULT).
const ARCHIVE_PAGE_LIMIT = 50;
// How close to the bottom of the list (px) the scroll position must
// get before the next page is fetched. Mirrors RUNS_APPEND_MARGIN_PX
// (runs.js) / EVENTS_PREPEND_MARGIN_PX (events-view.js).
const ARCHIVE_APPEND_MARGIN_PX = 600;
// The title-search input debounce (ms): one refetch per typing pause.
const ARCHIVE_SEARCH_DEBOUNCE_MS = 250;

function createChatArchiveListModule(deps) {
  const { el, state, api, render, onUnarchivedChat, schedule } = deps;

  // The live catalogue's array reference, stashed while archive mode
  // is on. The archive fetch REPLACES state.chats (the shared field
  // the list renders through); toggling back must restore the live
  // list first, or the archive rows would render under "Chats".
  // Refreshes landing while the mode is on are routed here through
  // absorbLive() — contents replaced IN PLACE so the reference the
  // exit path restores stays the one being updated — so the stash is
  // never a refresh behind and leaving archive mode always shows the
  // current live rows.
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

  // Enter archive mode: stash the live catalogue and load a FRESH
  // first page — re-entering resets paging (simpler than keeping the
  // previous pages, and the view mode is a browsing detour, not a
  // continuation).
  async function enter() {
    if (liveChats === null) liveChats = state.chats;
    // The filter resets with the pages: an old search from a previous
    // visit does not silently narrow the fresh first page.
    if (el.archiveSearch) el.archiveSearch.value = "";
    resetPaging();
    attachScroll();
    await loadPage(0, true);
  }

  // Leave archive mode: restore the live catalogue, drop the archive
  // fetch, and detach the scroll listener (the archive view owns no
  // scroll behavior in live mode). Callers re-render as needed.
  function exit() {
    state.archiveMode = false;
    // Bump the generation so an in-flight page fetch is stale and
    // dropped on arrival: appending its rows now would concatenate
    // archive rows onto the restored live catalogue.
    generation += 1;
    if (liveChats !== null) {
      state.chats = liveChats;
      liveChats = null;
    }
    detachScroll();
    removeSentinel();
  }

  // -- stash updates while the mode is on ------------------------------------

  // Replace the stashed live catalogue's CONTENTS in place (the array
  // reference is what exit() restores, so reassigning it here would
  // leave the exit path rendering the rows the refresh replaced).
  // Returns false when the module holds no stash (archive mode is off
  // or never entered), so the caller can fall back to its live path.
  function absorbLive(rows) {
    if (liveChats === null) return false;
    liveChats.length = 0;
    for (const row of rows) liveChats.push(row);
    return true;
  }

  // Drop one chat id from the stashed live catalogue, in place. The
  // `chat_archived` path in archive mode uses it: the chat left the
  // live catalogue, so it must not reappear when the mode ends. The
  // archive view's own row leaves through the shell's drop path
  // (state.chats holds the archive rows). Returns whether a row went.
  function dropStashedLive(chatId) {
    if (liveChats === null) return false;
    const index = liveChats.findIndex((c) => c.id === chatId);
    if (index === -1) return false;
    liveChats.splice(index, 1);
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

  // Fetch one page of archived chats. `replace` swaps the list with
  // the page's rows (the first page and every search result); an
  // append keeps the loaded rows and adds the page's — the server's
  // updated-DESC order is authoritative, so pages are NEVER re-sorted
  // locally (no sortChats over archived rows). A short page (fewer
  // rows than the limit) marks paging done: scrolling further stops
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
      const data = await api.listArchivedChats({
        limit: ARCHIVE_PAGE_LIMIT,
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
      paging.done = rows.length < ARCHIVE_PAGE_LIMIT;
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
  // The listener is armed while archive mode is on and detached on
  // exit; the in-flight and done guards live in maybeLoadMore.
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
        - el.chatList.clientHeight > ARCHIVE_APPEND_MARGIN_PX) return;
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
    if (el.chatList.querySelector("li.chat-archive-sentinel")) return;
    const row = h("li", {
      class: "chat-archive-sentinel",
      text: "Loading more...",
    });
    el.chatList.appendChild(row);
  }

  function removeSentinel() {
    const row = el.chatList.querySelector("li.chat-archive-sentinel");
    if (row && row.parentNode) row.parentNode.removeChild(row);
  }

  // -- title search -------------------------------------------------------------

  // The debounced search: typing pauses ARCHIVE_SEARCH_DEBOUNCE_MS,
  // then page 1 refetches with the title filter and REPLACES the list.
  // An empty box clears the filter.
  let searchTimer = null;

  function onSearchInput() {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      search();
    }, ARCHIVE_SEARCH_DEBOUNCE_MS);
  }

  function search() {
    const input = el.archiveSearch || {};
    const title = (input.value || "").trim();
    if (title === paging.title) return;
    // resetPaging clears the filter field first, so the new title is
    // set after the reset (which bumps the fetch generation).
    resetPaging();
    paging.title = title;
    loadPage(0, true);
  }

  // -- unarchive local apply ---------------------------------------------------

  // The shared unarchive apply, used by BOTH delivery paths — the
  // `chat_unarchived` stream event (another tab unarchived) and the
  // send-on-archived-chat path (the server unarchives on send, but this
  // tab must not depend on event delivery while its stream is attached
  // to the chat's own channel): when the chat is the open one, leave
  // archive mode, insert the record into the live catalogue (idempotent
  // by id), and keep it selected; otherwise just drop any archive-view
  // row. Idempotent: a duplicate apply is a no-op — and silent. The
  // toast fires only when the apply changed this tab's view (mode
  // exited, catalogue insertion, or archive-row drop), so a duplicate
  // apply — e.g. the chat was already unarchived and live here — adds
  // no noise. `message` overrides the toast (the send path names the
  // send); `record` is the chat record to insert into the live
  // catalogue when this tab does not already know the chat (the send
  // path has it from the server's unarchive-on-send response; a bare
  // stream event from another tab may not — the row then joins on the
  // next catalogue refresh, the accepted gap for an event-only
  // delivery).
  function applyUnarchive(chatId, record, message) {
    let changed = false;
    const selected = state.selected === chatId;
    if (selected && state.archiveMode) {
      exit();
      render();
      changed = true;
    }
    if (!state.archiveMode) {
      const known = state.chats.some((c) => c.id === chatId);
      if (!known) {
        onUnarchivedChat(chatId, record || null);
        changed = true;
      }
    } else {
      // The chat is not open here: drop its row from the archive view.
      const index = state.chats.findIndex((c) => c.id === chatId);
      if (index !== -1) {
        state.chats.splice(index, 1);
        changed = true;
      }
      render();
    }
    if (changed) toast(message || "Chat unarchived", "info");
  }

  function wireSearch() {
    if (el.archiveSearch) {
      el.archiveSearch.addEventListener("input", onSearchInput);
    }
  }

  return { enter, exit, applyUnarchive, wireSearch,
           absorbLive, dropStashedLive };
}
