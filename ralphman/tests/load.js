"use strict";

// Loads the client-side modules (plain browser scripts) into this context
// so tests can exercise them without a browser.

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { FakeElement } = require("./harness.js");

const STATIC_JS = path.join(__dirname, "..", "static", "js");

function loadClientModules() {
  const context = {
    console,
    // Resolve fetch lazily so installFetch() can swap it after load.
    fetch: (...args) => globalThis.fetch(...args),
    document: null,   // tests install their own fake DOM before booting
    // Minimal fake location so nav.js can sync the active view to the URL
    // hash. Tests can override `hash` before booting to simulate deep links.
    location: { hash: "" },
    window: {},
    createElement: (tag) => new FakeElement(tag),
    // `const` declarations in vm scripts do not become context properties,
    // so expose the modules the tests need explicitly.
    __exports: {},
    setInterval: () => 0,
    clearInterval: () => {},
    setTimeout: (fn) => { fn(); return 0; },
    clearTimeout: () => {},
    // confirm/alert are deliberately NOT provided: the app must use the
    // in-app confirmation dialogue instead of the browser dialogs.
  };
  vm.createContext(context);
  for (const file of ["api.js", "confirm.js", "nav.js", "goals.js", "chat.js",
                      "feeder.js", "runs.js", "current-loop.js", "settings.js"]) {
    const code = fs.readFileSync(path.join(STATIC_JS, file), "utf-8");
    vm.runInContext(code, context, { filename: file });
  }
  vm.runInContext(
    "Object.assign(__exports, { api, createConfirmModule, createNavModule, " +
    "createGoalsModule, createChatModule, createFeederModule, createRunsModule, " +
    "createCurrentLoopModule, createSettingsModule });",
    context);
  return Object.assign(context, context.__exports);
}

module.exports = { loadClientModules, STATIC_JS };
