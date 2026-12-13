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
  // plus the snapshot's generation time.
  function renderVerdict(data) {
    const status = (data && data.status) || "healthy";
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

  // One subsystem row: name, status badge, last publish time (relative,
  // with the staleness flag surfaced) and the arbitrary data payload as
  // a key/value list.
  function buildSubsystemRow(name, report) {
    const info = report || {};
    const status = info.effective_status || info.status || "unknown";
    const stale = Boolean(info.stale);
    const now = Date.now() / 1000;
    const published = h("span", {
      class: "meta health-row-published",
      text: formatAgo(info.published_at, now),
    });
    if (stale) {
      published.appendChild(h("span", { class: "health-row-stale", text: " (stale)" }));
    }
    const summary = h("div", { class: "health-row-summary" },
      h("span", { class: "health-row-name", text: name }),
      h("span", {
        class: "status health-status-badge " + healthStatusClass(status),
        text: status,
      }),
      published);
    return h("li", { class: "health-row" }, summary, buildDataList(info.data));
  }

  // The arbitrary payload as a key/value list. No field is hardcoded:
  // whatever keys the endpoint returns become rows, in the order it
  // returned them.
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
      dl.appendChild(h("dt", { class: "health-data-key", text: key }));
      dl.appendChild(h("dd", { class: "health-data-value", text: healthDataText(data[key]) }));
    }
    return dl;
  }

  function wire() {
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