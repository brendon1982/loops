"use strict";

// The workspace switcher flyout in the page header: when this server
// was launched through the control plane AND has at least one peer
// workspace, a chevron button appears next to the header title;
// clicking it opens a popover listing the peers (name + a stopped
// marker when the peer is not running), and selecting one navigates
// this tab to the peer's own page. The list stays live through the
// control plane's peers SSE stream: every frame is a full snapshot and
// replaces the rendered rows wholesale.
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
    // The open popover panel node, or null when closed.
    panel: null,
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
    state.entryUrl = entryUrl;
    state.host = host;
    renderTrigger(peers);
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

  // The chevron trigger next to the title (icon-only shared sizing;
  // title + aria-label carry the accessible name). The flyout panel is
  // built once, hidden, and toggled from here; it is appended to the
  // header so its absolute position resolves against it. The boot
  // snapshot seeds the rows.
  function renderTrigger(peers) {
    const trigger = h("button", {
      class: "workspace-switcher-trigger icon-only",
      title: "Switch workspace",
      on: { click: togglePanel },
    });
    // icon() returns trusted markup, so it goes through innerHTML —
    // as an h() child it would render as visible text.
    trigger.innerHTML = icon("chevron-down", { size: "sm" });
    trigger.setAttribute("aria-label", "Switch workspace");
    // The trigger lands directly after the title; the flyout is a
    // child of the header (positioned against it), not of the trigger.
    const header = el.title.parentNode;
    header.insertBefore(trigger, el.title.nextSibling);

    state.panel = h("div", { class: "workspace-switcher-flyout popover", hidden: true });
    state.list = h("ul", { class: "workspace-switcher-list item-list" });
    state.panel.appendChild(state.list);
    header.appendChild(state.panel);
    renderRows(peers);
  }

  function togglePanel() {
    if (!state.panel) return;
    state.panel.hidden = !state.panel.hidden;
  }

  // -- rows ------------------------------------------------------------------

  // Replace the rendered rows wholesale with a full snapshot (boot and
  // every stream frame share this path).
  function renderRows(peers) {
    if (!state.list) return;
    state.peers = Array.isArray(peers) ? peers : [];
    clear(state.list);
    for (const peer of state.peers) {
      state.list.appendChild(buildRow(peer));
    }
  }

  // One peer row: the name, a discreet stopped marker when the peer is
  // not running, and the whole row navigates the tab to the peer.
  function buildRow(peer) {
    const row = h("li", { class: "workspace-switcher-row" });
    row.appendChild(h("span", { class: "workspace-switcher-name", text: peer.name }));
    if (!peer.running) {
      row.appendChild(h("span", { class: "workspace-switcher-stopped", text: "stopped" }));
    }
    row.addEventListener("click", () => {
      window.location.assign(state.host + ":" + peer.port + "/");
    });
    return row;
  }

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