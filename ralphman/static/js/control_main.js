"use strict";

// Control plane bootstrap (static/js/control_main.js).
//
// The control plane's page loads the same view-registration convention
// as the full UI (registry.js), but the only view registered on this
// page is the switcher (workspaces.js). This bootstrap mirrors main.js:
// construct every registered view, wire it, run its initial refresh,
// and build the side navigation from the registrations. No event
// stream, no instance indicator, no board/chat modules — the control
// plane process does not serve their endpoints.

(function bootstrapControlPlane() {
  const confirmDialog = document.querySelector("confirm-dialog");

  const deps = {
    api,
    confirm: (message, options) => confirmDialog.ask(message, options),
    nav: {
      show: (view) => nav.show(view),
      module: (name) => modules[name],
    },
  };

  const modules = {};
  for (const entry of getViewRegistry()) {
    modules[entry.name] = entry.factory(deps);
  }
  for (const entry of getViewRegistry()) {
    modules[entry.name].wire();
  }

  const nav = createNavModule({
    api,
    el: {
      views: Object.fromEntries(getViewRegistry()
        .map((entry) => [entry.name, document.getElementById(entry.meta.viewId)])),
      navButtons: Array.from(document.querySelectorAll("nav.side-nav button")),
    },
    onShow: (view, previous) => {
      if (previous) {
        const prevEntry = getViewRegistry().find((e) => e.name === previous);
        if (prevEntry && prevEntry.meta.onLeave) {
          prevEntry.meta.onLeave(modules[previous]);
        }
      }
      const entry = getViewRegistry().find((e) => e.name === view);
      if (entry && entry.meta.onShow) entry.meta.onShow(modules[view]);
    },
  });
  nav.wire();

  // Deep-link support, falling back to the switcher: it is the only
  // view this page serves. (nav.show() redirects an unknown view to
  // "chat"; the registrations decide what is showable, and on this page
  // that is "workspaces" alone.)
  nav.show(nav.viewFromHash() || "workspaces");

  for (const entry of getViewRegistry()) {
    const mod = modules[entry.name];
    if (entry.meta.refresh) entry.meta.refresh(mod);
    for (const interval of entry.meta.intervals || []) {
      setInterval(() => {
        if (interval.whenActive && nav.active() !== entry.name) return;
        interval.run(mod);
      }, interval.ms);
    }
  }
})();
