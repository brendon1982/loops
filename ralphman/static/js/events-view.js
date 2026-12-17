"use strict";

// Events screen: the durable events queue (left) and the
// dead-letter store (right), side by side.
//
// Load-once + manual Refresh by design (explicit user requirement): the
// queue can hold a lot of data, so there is NO SSE subscription and NO
// polling here — the data is fetched when the screen is first shown and
// re-fetched only when the Refresh button is clicked. (The shared SSE
// stream in events.js belongs to the other views; this module never
// touches it.)
//
// Row rendering: one compact line per row (seq, channel, type, created
// via format.js formatDate). The payload is TRUNCATED on the row — the
// full pretty-printed JSON is revealed by clicking the row (a <pre>
// detail toggles under the summary line); clicking again hides it.
// Dead-letter rows additionally show consumer + error summary.
//
// Each panel has its own client-side filter box (the logs view's
// event-filter pattern): a case-insensitive "contains" search over the
// whole row record, applied to the in-memory row set — filtering
// never refetches. The count beside each box shows "N of M events".
//
// Both lists use the shared lazy windowing (window-list.js, extracted
// from the chat's chat-window.js): the full row set stays in
// memory, only the newest EVENTS_WINDOW_SIZE rows render initially, and
// older chunks are prepended on scroll-up.

// How many rows the initial render (and each prepend chunk) covers per
// list. Mirrors CHAT_WINDOW_SIZE (chat-window.js).
const EVENTS_WINDOW_SIZE = 100;

// How close to the top of the loaded window (px) the scroll position
// must get before the previous chunk is prepended. Mirrors
// CHAT_PREPEND_MARGIN_PX (chat-window.js).
const EVENTS_PREPEND_MARGIN_PX = 600;

function createEventsViewModule(deps) {
  const { api } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    queueList: byId("events-queue-list"),
    deadLetterList: byId("events-dead-letter-list"),
    cursors: byId("events-cursors"),
    refresh: byId("btn-refresh-events"),
    queueFilter: byId("events-queue-filter"),
    queueFilterCount: byId("events-queue-filter-count"),
    deadLetterFilter: byId("events-dead-letter-filter"),
    deadLetterFilterCount: byId("events-dead-letter-filter-count"),
  };

  // One state object per list: window-list.js reads state.allItems /
  // state.renderedFrom from it. The raw (unfiltered) row set lives in
  // state.<name>.raw so filtering re-renders from memory without a
  // refetch.
  const state = {
    queue: { allItems: [], renderedFrom: 0, raw: [] },
    deadLetter: { allItems: [], renderedFrom: 0, raw: [] },
    queueFilter: "",
    deadLetterFilter: "",
    loaded: false,
  };

  const queueWindow = createWindowListModule({
    container: el.queueList,
    state: state.queue,
    buildItem: buildQueueRow,
    windowSize: EVENTS_WINDOW_SIZE,
    prependMarginPx: EVENTS_PREPEND_MARGIN_PX,
    itemsKey: "allItems",
  });
  const deadLetterWindow = createWindowListModule({
    container: el.deadLetterList,
    state: state.deadLetter,
    buildItem: buildDeadLetterRow,
    windowSize: EVENTS_WINDOW_SIZE,
    prependMarginPx: EVENTS_PREPEND_MARGIN_PX,
    itemsKey: "allItems",
  });

  // Fetch both endpoints and render both lists. Called on first show
  // and on every Refresh click — never on a timer.
  async function refresh() {
    let queueData, deadLetterData;
    try {
      queueData = await api.eventsQueue();
    } catch (err) {
      renderEmptyItem(el.queueList, "empty error", err.message);
      queueData = null;
    }
    try {
      deadLetterData = await api.eventsDeadLetter();
    } catch (err) {
      renderEmptyItem(el.deadLetterList, "empty error", err.message);
      deadLetterData = null;
    }
    if (queueData) renderQueue(queueData);
    if (deadLetterData) renderDeadLetter(deadLetterData);
    state.loaded = true;
  }

  // One filter box + count span per list (the logs view's event-filter
  // pattern), wired with input + Escape-to-clear.
  const FILTER_INPUTS = {
    queue: () => ({ input: el.queueFilter, count: el.queueFilterCount }),
    deadLetter: () => ({ input: el.deadLetterFilter, count: el.deadLetterFilterCount }),
  };

  // Applies one list's current filter: re-renders from the raw set and
  // refreshes the count. The typed value in the box is the source of
  // truth (setFilter re-syncs it on Escape); a refresh keeps the
  // filter applied by calling this after rendering the fresh data.

  // -- client-side filtering (logs-view pattern) ---------------------------

  // Case-insensitive "contains" search over the whole row record: the
  // visible fields plus the pretty-printed payload, so a filter can
  // match on anything in the event.
  function rowSearchText(row) {
    const parts = [String(row.seq === undefined ? "" : row.seq)];
    if (row.channel) parts.push(String(row.channel));
    if (row.type) parts.push(String(row.type));
    if (row.consumer) parts.push(String(row.consumer));
    if (row.error) parts.push(String(row.error));
    parts.push(prettyPayload(row.payload));
    return parts.join("\n").toLowerCase();
  }

  function filterRows(rows, needle) {
    if (!needle) return rows;
    return rows.filter((row) => rowSearchText(row).includes(needle));
  }

  // Reads the list's filter box into state (trimmed, lowercased) and
  // re-renders the list from the raw set with the count updated.
  function setFilter(listName, value) {
    state[listName + "Filter"] = (value || "").trim().toLowerCase();
    applyFilter(listName);
  }

  // Re-renders one list from its raw set with the current needle and
  // count — no state mutation. This is what a refresh calls so the
  // freshly fetched data comes back filtered exactly as before.
  function applyFilter(listName) {
    const { input, count } = FILTER_INPUTS[listName]();
    const raw = state[listName].raw;
    const needle = state[listName + "Filter"];
    // Keep the box in sync with the needle (e.g. Escape cleared state
    // while the typed text was still in the input element).
    if (input && !needle && input.value) input.value = "";
    const shown = filterRows(raw, needle);
    renderRows(shown, raw.length, listName);
    updateFilterCount(count, needle, raw.length, shown.length);
  }

  function updateFilterCount(countEl, needle, total, shown) {
    if (!countEl) return;
    countEl.textContent = !needle
      ? "" : shown + " of " + total + " events";
  }

  // -- event queue (left panel) -------------------------------------------

  function renderQueue(data) {
    // Consumer cursors, unobtrusively under the panel header:
    // "watch-dispatcher @ 61076, chat-consumer @ 61076, ...".
    const cursors = data.cursors || {};
    const parts = Object.keys(cursors).map((name) => name + " @ " + cursors[name]);
    el.cursors.textContent = parts.length ? parts.join(", ") : "No consumer cursors yet";
    state.queue.raw = data.rows || [];
    applyFilter("queue");
  }

  // One shared windowed render for both lists: window rows from the
  // newest chunk of the (already filtered) set. listName picks the
  // state slot, row builder, window and empty message per list.
  const LIST_TARGETS = {
    queue: {
      state: "queue",
      element: () => el.queueList,
      window: () => queueWindow,
      filter: () => state.queueFilter,
      count: () => el.queueFilterCount,
      build: buildQueueRow,
      empty: "No events in the queue.",
    },
    deadLetter: {
      state: "deadLetter",
      element: () => el.deadLetterList,
      window: () => deadLetterWindow,
      filter: () => state.deadLetterFilter,
      count: () => el.deadLetterFilterCount,
      build: buildDeadLetterRow,
      empty: "No dead letters.",
    },
  };

  function renderRows(rows, total, listName) {
    const target = LIST_TARGETS[listName];
    const listState = state[target.state];
    const listEl = target.element();
    const windowMod = target.window();
    const needle = target.filter();
    updateFilterCount(target.count(), needle, total, rows.length);

    listState.allItems = rows;
    listState.renderedFrom = Math.max(0, rows.length - EVENTS_WINDOW_SIZE);
    clear(listEl);
    if (rows.length === 0) {
      windowMod.detach();
      const message = needle
        ? "No events match \"" + needle + "\"."
        : target.empty;
      renderEmptyItem(listEl, "empty", message);
      return;
    }
    // Plain appendChild per row (no fragment): the fake DOM in the test
    // harness only moves fragment children on insertBefore, and the
    // initial window render appends.
    for (let i = listState.renderedFrom; i < rows.length; i++) {
      listEl.appendChild(target.build(rows[i]));
    }
    windowMod.attach();
    // Tail-follow (the chat's landing behaviour): a full windowed
    // render — initial load, Refresh or a filter change — pins the
    // view to the newest end, so the screen opens on the latest
    // event instead of the top of the window. Prepend chunks never
    // reach here (the shared window-list preserves scroll position),
    // so scrolling up to read history is never disturbed.
    scrollBottom(listEl);
  }

  // One queue row: a compact summary line (seq, channel, type, created)
  // plus a hidden <pre> with the pretty-printed payload. Clicking the
  // row toggles the detail.
  function buildQueueRow(row) {
    // Some channels (e.g. goal.transition) echo the type verbatim; the
    // duplicated label adds nothing, so skip the channel chip then.
    const channel = row.channel || "?";
    const summary = h("div", { class: "events-row-summary" },
      h("span", { class: "events-row-seq", text: "#" + row.seq }),
      channel === row.type ? null
        : h("span", { class: "events-row-channel", text: channel }),
      h("span", { class: "events-row-type", text: row.type || "?" }),
      h("span", { class: "meta", text: formatDate(row.created) }));
    const detail = h("pre", { class: "events-row-detail", hidden: true },
      prettyPayload(row.payload));
    const li = h("li", { class: "events-row" }, summary, detail);
    li.addEventListener("click", () => { detail.hidden = !detail.hidden; });
    return li;
  }

  // -- dead-letter store (right panel) -------------------------------------

  function renderDeadLetter(data) {
    // An unavailable store is not a filterable set: keep the dedicated
    // placeholder instead of rendering an empty (filterable) list.
    if (data.available === false && !(data.rows || []).length) {
      state.deadLetter.raw = [];
      deadLetterWindow.detach();
      clear(el.deadLetterList);
      renderEmptyItem(el.deadLetterList, "empty",
        "Dead-letter store not available.");
      updateFilterCount(el.deadLetterFilterCount, state.deadLetterFilter, 0, 0);
      return;
    }
    state.deadLetter.raw = data.rows || [];
    applyFilter("deadLetter");
  }

  // The row builder per list: dead-letter rows carry consumer + error.
  function buildRow(row) {
    return state.deadLetter.raw.includes(row) || row.error !== undefined ||
      row.consumer !== undefined || el.deadLetterList.contains(row)
      ? buildDeadLetterRow(row) : buildQueueRow(row);
  }

  // One dead-letter row: the queue row's summary plus the consumer and
  // the error summary. Clicking toggles the payload detail.
  function buildDeadLetterRow(row) {
    // Same channel/type dedupe as the queue rows.
    const channel = row.channel || "?";
    const summary = h("div", { class: "events-row-summary" },
      h("span", { class: "events-row-seq", text: "#" + row.seq }),
      channel === row.type ? null
        : h("span", { class: "events-row-channel", text: channel }),
      h("span", { class: "events-row-type", text: row.type || "?" }),
      h("span", { class: "events-row-consumer", text: row.consumer || "?" }),
      h("span", { class: "meta", text: formatDate(row.created) }));
    const error = h("div", { class: "events-row-error" },
      truncate(row.error || "unknown error", 160));
    const detail = h("pre", { class: "events-row-detail", hidden: true },
      prettyPayload(row.payload));
    const li = h("li", { class: "events-row" }, summary, error, detail);
    li.addEventListener("click", () => { detail.hidden = !detail.hidden; });
    return li;
  }

  function prettyPayload(payload) {
    try {
      return JSON.stringify(payload, null, 2);
    } catch (_) {
      return String(payload);
    }
  }

  // The refresh icon precedes the label (the chat.js innerHTML pattern:
  // the markup is a trusted constant and the .icon guard keeps a
  // re-wire from duplicating the icon).
  function wire() {
    if (el.refresh && !el.refresh.querySelector(".icon")) {
      el.refresh.innerHTML = icon("arrow-path") + el.refresh.innerHTML;
    }
    el.refresh.addEventListener("click", refresh);
    for (const listName of ["queue", "deadLetter"]) {
      const { input } = FILTER_INPUTS[listName]();
      if (!input) continue;
      // The typed value is the source of truth: filter on every input.
      input.addEventListener("input", () => setFilter(listName, input.value));
      input.addEventListener("keydown", (ev) => {
        // Escape clears the box and the filter (logs-view pattern).
        if (ev.key === "Escape") setFilter(listName, "");
      });
    }
  }

  return { refresh, wire, state };
}

// Registration (registry.js): the screen loads once when first shown
// (onShow) and re-fetches only on the Refresh button — no intervals, no
// subscriptions (explicit user requirement). The boot-time
// refresh is the same load-once call (guarded by state.loaded), so the
// first show never double-fetches.
registerView("events", createEventsViewModule, {
  viewId: "events-view",
  refresh: (mod) => { if (!mod.state.loaded) mod.refresh(); },
  onShow: (mod) => { if (!mod.state.loaded) mod.refresh(); },
});
