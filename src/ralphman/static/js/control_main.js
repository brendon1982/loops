"use strict";

// Control plane bootstrap (static/js/control_main.js).
//
// The control plane's page loads the same view-registration convention
// as the full UI (registry.js), but the only view registered on this
// page is the switcher (workspaces.js). This bootstrap runs the same
// shared boot skeleton as main.js (app-boot-views.js): construct every
// registered view, wire it, run its initial refresh, and build the side
// navigation from the registrations. No event stream, no instance
// indicator, no board/chat modules — the control plane process does not
// serve their endpoints.

(function bootstrapControlPlane() {
  const confirmDialog = document.querySelector("confirm-dialog");

  // Shared services only (same shape as main.js's deps; boot() attaches
  // the cross-view nav seam to it). The deep-link fallback is the
  // switcher: it is the only view this page serves. (nav.show()
  // redirects an unknown view to "chat"; the registrations decide what
  // is showable, and on this page that is "workspaces" alone.)
  const deps = {
    api,
    confirm: (message, options) => confirmDialog.ask(message, options),
  };

  createAppBootViewsModule({
    deps,
    fallbackView: "workspaces",
  }).boot();
})();
