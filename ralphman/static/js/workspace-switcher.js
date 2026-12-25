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
    // The control plane's origin ("http://host:port"), or null until
    // the boot fetch resolves it. Peers and the events stream hang off
    // it; the row URLs are built as origin + ":port".
    origin: null,
    // The open popover panel node, or null when closed.
    panel: null,
    // The peers flyout's peers list container (lives in the panel).
    list: null,
    // The EventSource on <origin>/events, or null when unopened.
    stream: null,
    // The peers the rows were last rendered from.
    peers: [],
  };

  // -- boot -----------------------------------------------------------------

  // One-shot boot: resolve the control-plane origin from the status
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
    const origin = entryOrigin(entryUrl);
    if (!origin) return; // unexpected URL shape: leave the header static
    let peers;
    try {
      const resp = await fetch(origin + "/peers");
      if (!resp.ok) return;
      peers = (await resp.json()).peers;
    } catch (err) {
      // The control plane is unreachable: expected failure path.
      return;
    }
    // A solo workspace gets no affordance — no button, no stream.
    if (!Array.isArray(peers) || !peers.length) return;
    state.origin = origin;
    renderTrigger(peers);
    openStream();
  }

  // The origin ("scheme://host:port") part of the registry entry URL
  // ("<origin>/api/workspaces/<id>"). Null when the URL does not have
  // that shape (nothing to hang peers or the stream off).
  function entryOrigin(entryUrl) {
    const marker = "/api/workspaces/";
    const idx = entryUrl.indexOf(marker);
    if (idx === -1) return null;
    return entryUrl.slice(0, idx);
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
      window.location.assign(state.origin + ":" + peer.port + "/");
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
      state.stream = new EventSource(state.origin + "/events");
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