"use strict";

// The shared view-registration boot skeleton, used by both app entry
// points (main.js — the workspace server UI — and control_main.js — the
// control plane). The registration convention (registry.js) is one
// shape on both pages: build the shared deps seam, construct every
// registered view, wire them, build the side navigation (its view list
// comes from the registrations; its onShow behaviour is registration
// metadata), then run the initial refresh and the per-registration
// intervals. The two entries differ only in WHAT they add to the deps
// (the workspace server adds its shared event stream; the control plane
// adds nothing), the nav fallback view ("chat" vs "workspaces" — the
// only view the control plane's page serves), and the app-specific
// chrome after the skeleton (instance indicator, workspace name,
// icon catalog, stream teardown — main.js alone).
//
// Plain browser script (no modules): loaded before both entry points
// in foot.html / control_foot.html (tests/load.js mirrors both sets).
// The factory runs at page boot, past every declaration; it touches no
// DOM — the caller has already built the page's document.
//
// Closure dependencies are explicit (createAppBootViewsModule(options)):
//   deps — the entry's shared deps object (api, confirm, plus anything
//          the entry adds). Same object every view factory receives.
//          boot() attaches the nav seam to it (deps.nav): show(view)
//          switches views, module(name) returns an already-constructed
//          view module so one view can drive another (e.g. the board
//          opening a chat after an ask-agent action).
//   fallbackView — the view opened when the URL hash names no known
//          view (or none is present): the entry's default view.
//
// boot() returns { modules, nav } — the constructed view modules by
// name and the built nav module. The boot ORDER is fixed and identical
// on both entries (deps → construct → wire → nav → show → refresh /
// intervals); the entries must not reorder it.

function createAppBootViewsModule(options) {
  const { deps, fallbackView } = options || {};

  function boot() {
    // Construct and wire every registered view. The nav seam rides on
    // deps before the factories run: its closures resolve lazily (the
    // nav module and the module map do not exist during construction).
    const modules = {};
    let navModule = null;
    deps.nav = {
      show: (view) => navModule.show(view),
      module: (name) => modules[name],
    };
    for (const entry of getViewRegistry()) {
      modules[entry.name] = entry.factory(deps);
    }
    for (const entry of getViewRegistry()) {
      modules[entry.name].wire();
    }

    // Navigation: the view list comes from the registrations; onShow
    // behaviour (which views refresh when navigated to, and which
    // resources they drop when left) is registration metadata, not a
    // branch here.
    navModule = createNavModule({
      api: deps.api,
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
    navModule.wire();

    // Deep-link support: open the view named by the URL hash (e.g.
    // #board), falling back to the entry's default view.
    navModule.show(navModule.viewFromHash() || fallbackView);

    // Initial refresh and periodic intervals, per registration metadata.
    // An interval marked whenActive fires only while its view is the
    // active one.
    for (const entry of getViewRegistry()) {
      const mod = modules[entry.name];
      if (entry.meta.refresh) entry.meta.refresh(mod);
      for (const interval of entry.meta.intervals || []) {
        setInterval(() => {
          if (interval.whenActive
              && navModule.active() !== entry.name) return;
          interval.run(mod);
        }, interval.ms);
      }
    }

    return { modules, nav: navModule };
  }

  return { boot };
}
