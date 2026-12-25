"use strict";

// Shared fixtures for the <stylized-field> test modules (structure, the
// error state, the sheet wiring). Each module installs its own fake
// document through setup(): the element resolves the document global
// when it builds its control, so the fake document must be installed
// BEFORE any field is created.

const { buildDom } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const fs = require("fs");
const path = require("path");

const STATIC_DIR = path.join(__dirname, "..", "static");

// The per-module fixture state: setup() loads a fresh vm context (and
// so a fresh <stylized-field> class) and builds a document for it.
const state = { ctx: null, dom: null };

function setup(bodyHtml) {
  state.ctx = loadClientModules();
  state.dom = buildDom("<!DOCTYPE html><html><body></body></html>");
  state.ctx.document = state.dom;
  state.dom.body.innerHTML = bodyHtml || "";
  return state.dom;
}

// Builds one <stylized-field> with the given attribute markup. The
// fake harness's upgrade constructs the element class as a fresh
// instance and copies the original node's own keys (including
// `attributes`) onto it AFTERWARD — so the constructor runs before
// any attributes are attached and attribute reads there always see
// none. The element therefore exposes configure() as a public seam
// that stays reconfigurable until it has actually seen a
// configuration attribute: build the instance, transplant the parsed
// attributes, then configure() — the same end state as a browser,
// where the attributes exist at upgrade time and the constructor
// reads them. A `value` in the markup is the initial value applied
// before any baseline is taken (the in-test equivalent of setting
// the control's value before the form arms its baseline).
function makeField(attrMarkup) {
  const attrs = {};
  const attrRe = /([a-zA-Z0-9-]+)(?:=\s*(?:"([^"]*)"|'([^']*)'))?/g;
  let m;
  while ((m = attrRe.exec(attrMarkup)) !== null) {
    const value = m[2] !== undefined ? m[2] : m[3];
    attrs[m[1]] = value === undefined ? "" : value;
  }
  const el = new state.ctx.StylizedFieldElement("stylized-field");
  el.tagName = "STYLIZED-FIELD";
  el._ownerDocument = state.dom;
  el.attributes = attrs;
  el.configure();
  state.dom.body.appendChild(el);
  return el;
}

// The shadow-root internals of a field.
function parts(el) {
  const root = el.shadowRoot;
  return {
    label: root.querySelector("label"),
    hint: root.querySelector(".hint"),
    example: root.querySelector(".hint-example"),
  };
}

// Simulates a real user interaction with the field's inner control:
// dispatches the input event on the control (the surface the component's
// own listener sits on). A programmatic `.value =` write is NOT an
// interaction and never marks the field; tests that expect a marker must
// call this after the write. This mirrors the established pattern in
// settings-markers.test.js.
function touch(el) {
  el.control.dispatchEvent({ type: "input" });
}

// Reads a file under static/ (the component source, the sheet, a page
// partial) for the tests that assert on shipped markup and rules.
function readStatic(relative) {
  return fs.readFileSync(path.join(STATIC_DIR, relative), "utf-8");
}

module.exports = { setup, makeField, parts, touch, readStatic, state,
  STATIC_DIR };
