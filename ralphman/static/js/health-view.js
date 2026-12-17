"use strict";

// Health screen: the aggregate verdict plus one row per subsystem from
// the read-only health snapshot endpoint.
//
// Load-once + manual Refresh by design, like the events screen: the
// snapshot is fetched when the screen is first shown and re-fetched only
// when the Refresh button is clicked. No SSE subscription, no polling.
//
// The endpoint's per-subsystem ``data`` payload is arbitrary, so the
// row renderer never names a field: it iterates whatever keys the
// snapshot carries and renders them as a key/value list. A subsystem
// whose last publish is older than its staleness threshold is flagged
// ``stale`` by the aggregator and is visually distinct even when its
// last reported status was healthy.

// The known statuses, in triage order. Anything else the endpoint
// reports is preserved verbatim (rendered with the neutral class).
const HEALTH_STATUSES = ["healthy", "degraded", "wedged"];

// The CSS class that carries a status's color (see css/status.css).
function healthStatusClass(status) {
  return HEALTH_STATUSES.includes(status) ? status : "unknown";
}

// "3s ago" / "2m ago" / "1h ago" from a unix-seconds timestamp and the
// current time. Null-safe: a missing timestamp renders as "never".
function formatAgo(epochSeconds, nowSeconds) {
  if (!epochSeconds) return "never";
  const seconds = Math.max(0, Math.round(nowSeconds - epochSeconds));
  if (seconds < 60) return seconds + "s ago";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return minutes + "m ago";
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return hours + "h ago";
  return Math.floor(hours / 24) + "d ago";
}

// "22:14:07" (local wall-clock time) from a unix-seconds timestamp, so
// the operator can correlate the heartbeat with other logs. Null-safe:
// a missing timestamp renders as "".
function formatClock(epochSeconds) {
  if (!epochSeconds) return "";
  const d = new Date(epochSeconds * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
}

// The staleness threshold as display text: whole seconds render bare
// ("120s"), fractional ones keep one decimal ("0.5s"). Null-safe.
function formatThreshold(seconds) {
  if (seconds === null || seconds === undefined) return "";
  const rounded = Math.round(seconds * 10) / 10;
  return (Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1)) + "s";
}

// One data value as display text: objects/arrays are pretty-printed,
// everything else is stringified.
function healthDataText(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch (_) {
      return String(value);
    }
  }
  return String(value);
}

function createHealthViewModule(deps) {
  const { api } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    verdict: byId("health-verdict"),
    generated: byId("health-generated"),
    list: byId("health-list"),
    refresh: byId("btn-refresh-health"),
  };

  const state = { loaded: false };

  // Fetch the snapshot and render it. Called on first show and on every
  // Refresh click — never on a timer.
  async function refresh() {
    let data;
    try {
      data = await api.health();
    } catch (err) {
      renderEmptyItem(el.list, "empty error", err.message);
      renderVerdict(null);
      state.loaded = true;
      return;
    }
    renderVerdict(data);
    renderSubsystems(data);
    state.loaded = true;
  }

  // The aggregate verdict at the top of the screen: the status badge
  // plus the snapshot's generation time. A failed fetch (data === null)
  // or a snapshot without a status renders a neutral "unknown" badge —
  // never a default "healthy" one, which would masquerade a broken
  // endpoint as a healthy system.
  function renderVerdict(data) {
    const status = (data && data.status) || "unknown";
    el.verdict.textContent = "";
    el.verdict.appendChild(h("span", {
      class: "status health-verdict-badge " + healthStatusClass(status),
      text: status,
    }));
    el.generated.textContent = data && data.generated_at
      ? "Snapshot " + formatAgo(data.generated_at, Date.now() / 1000)
      : "";
  }

  function renderSubsystems(data) {
    const subsystems = (data && data.subsystems) || {};
    const names = Object.keys(subsystems);
    clear(el.list);
    if (names.length === 0) {
      renderEmptyItem(el.list, "empty", "No subsystems reporting.");
      return;
    }
    // Plain appendChild per row (no fragment): the fake DOM in the test
    // harness only moves fragment children on insertBefore.
    for (const name of names) {
      el.list.appendChild(buildSubsystemRow(name, subsystems[name]));
    }
  }

  // One subsystem row, stacked in three regions:
  //   1. a heading row — the subsystem name on the left, the status
  //      badge and the last-publish time on the right;
  //   2. a muted subheading — the absolute clock time, the staleness
  //      threshold and the stale flag as secondary context;
  //   3. the arbitrary data payload, filling the row's full width as a
  //      responsive grid of key/value pairs.
  function buildSubsystemRow(name, report) {
    const info = report || {};
    const status = info.effective_status || info.status || "unknown";
    const stale = Boolean(info.stale);
    const now = Date.now() / 1000;
    // The relative time is the primary freshness signal; it sits with
    // the badge on the heading row's right side.
    const published = h("span", { class: "health-row-published" },
      h("span", { class: "health-row-ago", text: formatAgo(info.published_at, now) }));
    // The subheading carries the secondary freshness context: the
    // absolute clock time and the staleness threshold, plus the stale
    // flag when the aggregator raised it.
    const subParts = [];
    const clock = formatClock(info.published_at);
    if (clock) {
      subParts.push(h("span", { class: "health-row-clock", text: clock }));
    }
    const threshold = formatThreshold(info.stale_threshold);
    if (threshold) {
      subParts.push(h("span", { class: "health-row-threshold", text: "threshold " + threshold }));
    }
    if (stale) {
      subParts.push(h("span", { class: "health-row-stale", text: "(stale)" }));
    }
    const heading = h("div", { class: "health-row-heading" },
      h("span", { class: "health-row-name", text: name }),
      h("span", { class: "health-row-right" },
        published,
        h("span", {
          class: "status health-status-badge " + healthStatusClass(status),
          text: status,
        })));
    const subheading = subParts.length > 0
      ? h("div", { class: "meta health-row-sub" }, ...subParts)
      : null;
    // A stale row, or one whose effective status is wedged, carries an
    // extra accent class so the CSS can mark it with a warning-colored
    // edge — even when its last reported status was healthy.
    const accent = (stale || status === "wedged") ? " health-row-stale" : "";
    const row = h("li", { class: "health-row" + accent }, heading);
    if (subheading) row.appendChild(subheading);
    row.appendChild(buildDataList(info.data));
    return row;
  }


  // The arbitrary payload as a grid of key/value pairs. No field is
  // hardcoded: whatever keys the endpoint returns become pairs, in the
  // order it returned them. Each pair is one grid cell, so the pairs
  // wrap across the row's full width instead of collapsing into a
  // single narrow column.
  function buildDataList(data) {
    if (!data || typeof data !== "object") {
      return h("div", { class: "health-row-data" },
        h("span", { class: "meta", text: "no data" }));
    }
    const keys = Object.keys(data);
    if (keys.length === 0) {
      return h("div", { class: "health-row-data" },
        h("span", { class: "meta", text: "no data" }));
    }
    const dl = h("dl", { class: "health-row-data" });
    for (const key of keys) {
      dl.appendChild(h("div", { class: "health-data-pair" },
        h("dt", { class: "health-data-key", text: key }),
        h("dd", { class: "health-data-value", text: healthDataText(data[key]) })));
    }
    return dl;
  }

  // The refresh icon precedes the label (the chat.js innerHTML pattern:
  // the markup is a trusted constant and the .icon guard keeps a
  // re-wire from duplicating the icon).
  function wire() {
    if (el.refresh && !el.refresh.querySelector(".icon")) {
      el.refresh.innerHTML = icon("arrow-path") + el.refresh.innerHTML;
    }
    el.refresh.addEventListener("click", refresh);
  }

  return { refresh, wire, state };
}

// Registration (registry.js): the screen loads once when first shown
// (onShow) and re-fetches only on the Refresh button — no intervals, no
// subscriptions. The boot-time refresh is the same load-once call
// (guarded by state.loaded), so the first show never double-fetches.
registerView("health", createHealthViewModule, {
  viewId: "health-view",
  refresh: (mod) => { if (!mod.state.loaded) mod.refresh(); },
  onShow: (mod) => { if (!mod.state.loaded) mod.refresh(); },
});