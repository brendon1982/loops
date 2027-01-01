"use strict";

// The workspace switcher flyout in the page header: when this server
// was launched through the control plane AND has at least one peer
// workspace, a chevron button appears next to the header title;
// clicking it (or the title text itself) opens a popover led by a
// "Back to control plane" row
// (navigating to the control plane's UI, port included), a separator,
// then the peer rows (name + a stopped marker when the peer is not
// running). Selecting a running peer navigates this tab to its own
// page; a stopped peer's row is disabled (aria-disabled, muted, no
// navigation). The list stays live through the control plane's peers
// SSE stream: every frame is a full snapshot and replaces the rendered
// rows wholesale. Like the other flyouts, it dismisses on an outside
// click or Escape (the document-level listener discipline).
//
// Every failure path is expected behavior, not a bug: a standalone
// launch (no control-plane URL in /api/status), a failed peers fetch,
// or a stream error each leave the header exactly as it is today —
// no button, no stream.

function createWorkspaceSwitcherModule(deps) {
  const { api } = deps;
  const el = { title: document.getElementById("app-title") };
  const state = {
    // The control plane's entry base URL
    // ("<origin>/api/workspaces/<id>"), or null until the boot fetch
    // resolves it. The peers GET and the events stream hang off it as
    // sub-paths; the peer row URLs are built from state.host plus the
    // peer's port.
    entryUrl: null,
    // The scheme://host of the control plane (from the entry URL),
    // used as the navigation base for peer rows.
    host: null,
    // The control plane origin WITH its port (from the entry URL) —
    // the destination of the "Back to control plane" row, which leads
    // to the control plane's own UI shell. Unlike peer rows, the port
    // must be kept.
    controlPlaneOrigin: null,
    // The open popover panel node, or null when closed.
    panel: null,
    // The chevron trigger and the header (the panel's positioned
    // host): kept for the positioning helper's seat on every open.
    trigger: null,
    header: null,
    // The peers flyout's peers list container (lives in the panel).
    list: null,
    // The EventSource on <entryUrl>/events, or null when unopened.
    stream: null,
    // The peers the rows were last rendered from.
    peers: [],
  };

  // -- boot -----------------------------------------------------------------

  // One-shot boot: resolve the control-plane entry URL from the status
  // endpoint, fetch the peers, and only then touch the header. Every
  // early return leaves the static header untouched.
  async function boot() {
    if (!el.title) return;
    let status;
    try {
      status = await api.status();
    } catch (err) {
      // Standalone launch or a failing status endpoint: expected.
      return;
    }
    const entryUrl = status && status.control_plane;
    if (!entryUrl) return; // standalone launch: no switcher, by design
    // Each peer row navigates to the peer's own host. A peer workspace
    // is launched by (and listens on the same machine as) the control
    // plane, so the navigation base is the control plane URL's origin
    // with its port stripped ("scheme://host"); status.host is bare
    // (no scheme) and cannot be used directly.
    const host = entryHost(entryUrl);
    if (!host) return; // unexpected URL shape: leave the header static
    let peers;
    try {
      const resp = await fetch(entryUrl + "/peers");
      if (!resp.ok) return;
      peers = (await resp.json()).peers;
    } catch (err) {
      // The control plane is unreachable: expected failure path.
      return;
    }
    // A solo workspace gets no affordance — no button, no stream.
    if (!Array.isArray(peers) || !peers.length) return;
    // The control-plane row's destination: the entry URL's origin with
    // its port intact (peer rows strip the port; this row must not).
    const marker = "/api/workspaces/";
    const controlPlaneOrigin = entryUrl.slice(0, entryUrl.indexOf(marker));
    state.entryUrl = entryUrl;
    state.host = host;
    state.controlPlaneOrigin = controlPlaneOrigin;
    renderTrigger(peers);
    wireOutside();
    openStream();
  }

  // The scheme://host part of the registry entry URL
  // ("<origin>/api/workspaces/<id>"), with the port stripped so peer
  // rows can append their own port. Null when the URL does not have
  // that shape (nothing to navigate peer rows to).
  function entryHost(entryUrl) {
    const marker = "/api/workspaces/";
    const idx = entryUrl.indexOf(marker);
    if (idx === -1) return null;
    const origin = entryUrl.slice(0, idx);
    // Strip the port from "scheme://host:port" (leave "scheme://host"
    // and any IPv6 bracketed host untouched).
    const schemeEnd = origin.indexOf("://");
    if (schemeEnd === -1) return origin;
    const rest = origin.slice(schemeEnd + 3);
    const hostEnd = rest.lastIndexOf(":");
    if (hostEnd === -1) return origin;
    const hostPart = rest.slice(0, hostEnd);
    if (hostPart.includes("]")) return origin; // IPv6 literal: keep as-is
    return origin.slice(0, schemeEnd + 3) + hostPart;
  }

  // -- trigger + flyout rendering --------------------------------------------

  // The chevron trigger next to the title: a plain clickable icon (the
  // chat three-dots idiom — a span carrying the icon via the html: prop,
  // muted at rest and lit on hover), not an icon button. The title
  // itself toggles the flyout too (the user-testing ask: clicking the
  // heading text should work like clicking the chevron). Both triggers
  // stop propagation so their click cannot reach the document-level
  // outside-dismissal listener (the row-flyout / message-menu
  // discipline). The flyout panel is built once, hidden, and toggled
  // from here; it is appended to the header (its positioned ancestor)
  // and seated by the shared positioning helper (popover-position.js)
  // 4px below the chevron trigger on every open — the CSS fallback
  // seat stands in environments without a layout engine. The boot
  // snapshot seeds the rows.
  function renderTrigger(peers) {
    const trigger = h("span", {
      class: "workspace-switcher-trigger",
      title: "Switch workspace",
      html: icon("chevron-down", { size: "sm" }),
      on: { click: triggerClick },
    });
    trigger.setAttribute("aria-label", "Switch workspace");
    // The trigger lands directly after the title; the flyout is a
    // child of the header (the positioned host), not of the trigger.
    const header = el.title.parentNode;
    state.trigger = trigger;
    state.header = header;
    header.insertBefore(trigger, el.title.nextSibling);
    // The heading text is a second trigger: same toggle, and the
    // pointer cursor arrives via the modifier class (layout.css).
    el.title.addEventListener("click", triggerClick);
    el.title.classList.add("workspace-switcher-title");

    state.panel = h("div", { class: "workspace-switcher-flyout popover", hidden: true });
    state.list = h("ul", { class: "workspace-switcher-list item-list" });
    state.panel.appendChild(state.list);
    header.appendChild(state.panel);
    renderRows(peers);
  }

  // Seat the panel against the chevron trigger: the vertical placement
  // only ("below" — horizontal stays the stylesheet's left, keeping
  // the flyout aligned with the title block). The inline offsets the
  // helper writes override the stylesheet's fallback seat in real
  // layouts; the shim-guard makes this a no-op without geometry.
  function seatPanel() {
    positionAnchoredPopover(state.panel, {
      host: state.header,
      anchor: state.trigger,
      side: "below",
      gap: 4,
    });
  }

  // A trigger click: stop the bubble (it must not reach the document
  // outside-dismissal listener wired in wireOutside), then toggle.
  function triggerClick(event) {
    if (event && event.stopPropagation) event.stopPropagation();
    togglePanel();
  }

  function togglePanel() {
    if (!state.panel) return;
    state.panel.hidden = !state.panel.hidden;
    if (!state.panel.hidden) seatPanel();
  }

  // Close the flyout (hidden, not torn down) — the shared
  // outside-dismissal idiom of the row flyout / message menu.
  function closePanel() {
    if (!state.panel) return;
    state.panel.hidden = true;
  }

  // One document-level listener: outside clicks (anything outside the
  // open panel — panel-internal clicks stop propagation at the row
  // level, the triggers stop theirs in triggerClick) and Escape close
  // the flyout. Wired once from boot.
  function wireOutside() {
    if (typeof document === "undefined" || !document.addEventListener) return;
    document.addEventListener("click", (event) => {
      if (!state.panel || state.panel.hidden) return;
      if (event.target === state.panel
          || (state.panel.contains && state.panel.contains(event.target))) {
        return;
      }
      closePanel();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closePanel();
    });
  }

  // -- rows ------------------------------------------------------------------

  // Replace the rendered rows wholesale with a full snapshot (boot and
  // every stream frame share this path): the control-plane row first,
  // a separator, then one row per peer.
  function renderRows(peers) {
    if (!state.list) return;
    state.peers = Array.isArray(peers) ? peers : [];
    clear(state.list);
    state.list.appendChild(buildControlPlaneRow());
    state.list.appendChild(h("li", { class: "workspace-switcher-separator" }));
    for (const peer of state.peers) {
      state.list.appendChild(buildRow(peer));
    }
  }

  // The "Back to control plane" row: navigates the tab to the control
  // plane's UI shell at its origin with the port kept.
  function buildControlPlaneRow() {
    const row = h("li", { class: "workspace-switcher-row" });
    row.appendChild(h("span", {
      class: "workspace-switcher-name",
      text: "Back to control plane",
    }));
    row.addEventListener("click", () => {
      window.location.assign(state.controlPlaneOrigin + "/");
    });
    return row;
  }

  // One peer row: the name, a discreet stopped marker when the peer is
  // not running. Running rows navigate the tab to the peer; stopped
  // rows are disabled — the accessible disabled state (aria-disabled;
  // <li> cannot carry the native disabled attribute) plus a click
  // guard, no navigation. Rows re-render wholesale on every snapshot,
  // so no manual enable/disable bookkeeping is needed.
  function buildRow(peer) {
    const running = !!peer.running;
    const row = h("li", { class: "workspace-switcher-row" });
    if (!running) {
      row.setAttribute("aria-disabled", "true");
      row.classList.add("disabled");
    }
    row.appendChild(h("span", { class: "workspace-switcher-name", text: peer.name }));
    if (!running) {
      row.appendChild(h("span", { class: "workspace-switcher-stopped", text: "stopped" }));
    }
    if (running) {
      row.addEventListener("click", (event) => {
        // Stop the bubble: the click must not reach the document-level
        // outside-dismissal listener (the row-flyout discipline).
        if (event && event.stopPropagation) event.stopPropagation();
        window.location.assign(state.host + ":" + peer.port + "/");
      });
    }
    return row;
  }

  // (The "Back to control plane" row navigates the tab away, so its
  // click needs no stopPropagation — the dismissal listener only fires
  // while the panel is open and the page is leaving anyway.)

  // -- stream ------------------------------------------------------------------

  // The peers SSE stream: every frame (the initial snapshot and each
  // peers_updated) carries a full snapshot replacing the rows. An
  // error just leaves the rendered state as-is; EventSource's own
  // reconnect handles a dropped connection, so there is no re-connect
  // logic here.
  function openStream() {
    try {
      state.stream = new EventSource(state.entryUrl + "/events");
    } catch (err) {
      return; // a failed stream construction leaves the static list
    }
    state.stream.addEventListener("peers_updated", (event) => {
      try {
        const payload = JSON.parse(event.data);
        renderRows(payload.peers);
      } catch (err) {
        // A malformed frame leaves the last rendered rows standing.
      }
    });
  }

  return { boot };
}