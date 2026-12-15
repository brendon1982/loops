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
  };

  // One state object per list: window-list.js reads state.allItems /
  // state.renderedFrom from it.
  const state = {
    queue: { allItems: [], renderedFrom: 0 },
    deadLetter: { allItems: [], renderedFrom: 0 },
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

  // -- event queue (left panel) -------------------------------------------

  function renderQueue(data) {
    // Consumer cursors, unobtrusively under the panel header:
    // "watch-dispatcher @ 61076, chat-consumer @ 61076, ...".
    const cursors = data.cursors || {};
    const parts = Object.keys(cursors).map((name) => name + " @ " + cursors[name]);
    el.cursors.textContent = parts.length ? parts.join(", ") : "No consumer cursors yet";

    const rows = data.rows || [];
    state.queue.allItems = rows;
    state.queue.renderedFrom = Math.max(0, rows.length - EVENTS_WINDOW_SIZE);
    clear(el.queueList);
    if (rows.length === 0) {
      queueWindow.detach();
      renderEmptyItem(el.queueList, "empty", "No events in the queue.");
      return;
    }
    // Plain appendChild per row (no fragment): the fake DOM in the test
    // harness only moves fragment children on insertBefore, and the
    // initial window render appends.
    for (let i = state.queue.renderedFrom; i < rows.length; i++) {
      el.queueList.appendChild(buildQueueRow(rows[i]));
    }
    queueWindow.attach();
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
    const rows = data.rows || [];
    state.deadLetter.allItems = rows;
    state.deadLetter.renderedFrom = Math.max(0, rows.length - EVENTS_WINDOW_SIZE);
    clear(el.deadLetterList);
    if (rows.length === 0) {
      deadLetterWindow.detach();
      renderEmptyItem(el.deadLetterList, "empty",
        data.available === false
          ? "Dead-letter store not available."
          : "No dead letters.");
      return;
    }
    for (let i = state.deadLetter.renderedFrom; i < rows.length; i++) {
      el.deadLetterList.appendChild(buildDeadLetterRow(rows[i]));
    }
    deadLetterWindow.attach();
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

  function wire() {
    el.refresh.addEventListener("click", refresh);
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
