"use strict";

// registry.js — the view registration convention.
//
// Each view module declares itself here instead of main.js knowing every
// module by name:
//
//   registerView("myview", createMyViewModule, {
//     viewId: "myview-view",          // the view container's element id
//     refresh: (mod) => mod.refresh(),// initial refresh at boot
//     onShow: (mod) => mod.refresh(), // refresh when navigated to
//     intervals: [                    // optional periodic refreshes
//       { ms: 5000, run: (mod) => mod.refresh() },
//       { ms: 10000, run: (mod) => mod.refresh(), whenActive: true },
//     ],
//   });
//
// main.js iterates the registrations: construct, wire, initial refresh,
// start intervals. Adding a view is one new module file, one partial, one
// nav button and one registerView call — no main.js changes.

const viewRegistry = [];

function registerView(name, factory, meta) {
  viewRegistry.push({ name, factory, meta: meta || {} });
}

function getViewRegistry() {
  return viewRegistry;
}
