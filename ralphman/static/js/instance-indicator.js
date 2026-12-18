"use strict";

// Instance identity indicator (page header): names the workspace
// directory (and the instance, when set) this server instance serves,
// so users running N instances side by side can tell them apart.
//
// Fetched once at boot from the status endpoint; the server is the
// only source of identity (paths can be reconfigured under a running
// server), and the indicator hides itself when the fetch fails so a
// broken status call never leaves a stale or misleading label.

function createInstanceIndicatorModule(deps) {
  const { api } = deps;
  const el = { indicator: document.getElementById("instance-indicator") };

  // "C:\ws\alpha" / "alpha" — the directory the server runs against,
  // prefixed with the instance name when one is set.
  function label(status) {
    const dir = status.workspace_directory || "unknown workspace";
    return status.instance ? status.instance + " — " + dir : dir;
  }

  // Full identity in the tooltip: both directories and the bound port.
  function tooltip(status) {
    const lines = [
      "Workspace directory: " + (status.workspace_directory || "?"),
      "Data directory: " + (status.data_directory || "?"),
    ];
    if (status.port) {
      lines.push("Port: " + (status.host || "") + ":" + status.port);
    }
    return lines.join("\n");
  }

  async function refresh() {
    if (!el.indicator) return;
    try {
      const status = await api.status();
      el.indicator.textContent = label(status);
      el.indicator.title = tooltip(status);
      el.indicator.hidden = false;
    } catch (err) {
      // Best-effort: a failed status fetch just leaves the indicator
      // hidden (the app is fully usable without it).
      el.indicator.hidden = true;
    }
  }

  return { refresh };
}
