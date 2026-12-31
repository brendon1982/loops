"use strict";

// Workspace name in the page header: when this server was launched
// through the control plane, /api/status reports its registry entry
// URL and the header shows the entry's name instead of the static
// "RalphMan".
//
// Fetched once at boot; best-effort on every path (no control-plane
// URL, status fetch failure, cross-origin fetch failure, non-200,
// missing name) — the static heading simply stands.

function createWorkspaceNameModule(deps) {
  const { api } = deps;
  const el = { title: document.getElementById("app-title") };

  async function refresh() {
    if (!el.title) return;
    try {
      const status = await api.status();
      const url = status && status.control_plane;
      if (!url) return; // static heading stands
      // A failed lookup after the registry entry was deleted (or its id
      // went stale) is expected behavior, not a bug to fix.
      const resp = await fetch(url);
      if (!resp.ok) return;
      const entry = await resp.json();
      if (entry && entry.name) el.title.textContent = entry.name;
    } catch (err) {
      // Best-effort: any failure leaves the static heading untouched.
    }
  }

  return { refresh };
}