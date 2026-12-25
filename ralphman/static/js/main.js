"use strict";

// RalphMan application entry point.
// Builds the shared services, then iterates the view registrations
// (registry.js): construct, wire, initial refresh, intervals. Adding a
// view is one new module file, one partial, one nav button and one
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
  // (see registry.js), so there is no per-view el map here. `nav` is the
  // cross-view navigation seam: show(view) switches views (the nav module
  // is built below; the call resolves it lazily), module(name) returns an
  // already-constructed view module so one view can drive another (e.g.
  // the board opening a chat after an ask-agent action).
  const deps = {
    api,
    confirm: (message, options) => confirmDialog.ask(message, options),
    stream,
    nav: {
      show: (view) => nav.show(view),
      module: (name) => modules[name],
    },
  };

  // Construct and wire every registered view.
  const modules = {};
  for (const entry of getViewRegistry()) {
    modules[entry.name] = entry.factory(deps);
  }
  for (const entry of getViewRegistry()) {
    modules[entry.name].wire();
  }

  // Navigation: the view list comes from the registrations; onShow
  // behaviour (which views refresh when navigated to) is registration
  // metadata, not a branch here.
  const nav = createNavModule({
    api,
    el: {
      views: Object.fromEntries(getViewRegistry()
        .map((entry) => [entry.name, document.getElementById(entry.meta.viewId)])),
      navButtons: Array.from(document.querySelectorAll("nav.side-nav button")),
    },
    onShow: (view, previous) => {
      // The view being left gets a chance to drop per-key resources
      // (e.g. its SSE channel stream) before the new view attaches.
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

  // Deep-link support: open the view named by the URL hash (e.g. #board),
  // falling back to the chat view for an empty or unknown hash.
  nav.show(nav.viewFromHash() || "chat");

  // Initial refresh and periodic intervals, per registration metadata.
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
