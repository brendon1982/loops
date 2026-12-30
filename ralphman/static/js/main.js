"use strict";

// RalphMan application entry point.
// Builds the shared services, then runs the shared view-registration
// boot skeleton (app-boot-views.js over registry.js's registrations):
// construct, wire, nav, initial refresh, intervals. Adding a view is
// one new module file, one partial, one nav button and one
// registerView call — nothing in this file changes.

(function bootstrap() {
  // The in-app confirmation dialogue is a <confirm-dialog> custom
  // element in the page; ask() is its public API.
  const confirmDialog = document.querySelector("confirm-dialog");

  // The shared multi-stream event registry. Views attach what they
  // need (the chat module: the selected chat's stream plus the global
  // "chats" channel; the board module: a permanent board channel
  // stream plus per-dialog overlays); every attachment stays live until
  // it is closed per-key or the page is hidden (tab close / navigation
  // away) closes them all.
  const stream = createEventStream({ api });

  // Shared services only: every view module resolves its own elements
  // (see registry.js), so there is no per-view el map here.
  const deps = {
    api,
    confirm: (message, options) => confirmDialog.ask(message, options),
    stream,
  };

  // The view-registration boot skeleton (construct → wire → nav seam →
  // show → refresh/intervals) is shared with the control plane's entry
  // (app-boot-views.js); boot() attaches the cross-view nav seam to
  // deps itself. This entry's additions are the event stream in the
  // deps seam above and the chrome below; the fallback view for an
  // empty or unknown hash is the chat view.
  createAppBootViewsModule({
    deps,
    fallbackView: "chat",
  }).boot();

  // Instance identity indicator: fetch the server's status once and
  // name the workspace directory (and instance) in the header, so N
  // side-by-side instances are distinguishable. The indicator resolves
  // its own element (shared chrome, not a registered view), so this is
  // the only DOM lookup here beyond the confirm dialog and nav.
  createInstanceIndicatorModule({ api }).refresh();

  // Workspace name in the header: when launched through the control
  // plane, swap the static "RalphMan" heading for the registry entry's
  // name. Best-effort like the indicator: any failure path leaves the
  // static heading untouched.
  createWorkspaceNameModule({ api }).refresh();

  // Workspace switcher flyout: when launched through the control plane
  // with peers, a chevron next to the header title opens a popover of
  // the peer workspaces (live via the control plane's peers stream).
  // Best-effort like the two above: any failure path leaves the header
  // exactly as it is today — no button, no stream.
  createWorkspaceSwitcherModule({ api }).boot();

  // Per-tool icon catalog: fetched once and installed into the shared
  // tool-call summary (setToolIconCatalog, tool-bubble.js). Best-effort
  // by contract: until it lands (or if it fails) every tool-call summary
  // renders with the wrench fallback, so a late or missing catalog only
  // changes icons, never rendering.
  api.toolIcons().then((data) => {
    setToolIconCatalog(data && data.icons);
  }).catch((err) => {
    console.error("tool icon catalog fetch failed", err);
  });

  // Close the event stream when the page is hidden so the server's SSE
  // handler thread notices the dead connection and exits.
  window.addEventListener("pagehide", () => stream.close());
})();
