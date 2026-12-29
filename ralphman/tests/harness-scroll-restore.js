"use strict";

// The hidden/scroll restoration half of the fake DOM, attached by
// harness-dom.js at load (same split pattern as harness-events.js):
// it models Chromium's save-on-hide / restore-on-unhide scroll
// behavior for the `hidden` attribute.
//
// The browser SAVES the scroll positions of scrollable descendants
// when an element (or an ancestor) becomes display:none, and RE-
// APPLIES them during the layout pass that runs when it becomes
// visible again — ASYNCHRONOUSLY, after the synchronous writes of
// the toggling code land. A page that pins scroll areas (to the top
// on open, to the bottom in a thread) at a visibility seam therefore
// LOSES that race unless it defers its write past the restoration.
// This model reproduces the race faithfully:
//   - hide: a scrollable descendant's position is saved on the
//     element carrying `hidden` (captured BEFORE the element flips,
//     so the subtree's own state still reads visibly);
//   - unhide: the saved position is re-applied on a deferred turn
//     (mirroring the post-layout restore pass), clamped to the new
//     extent. A write by the page AFTER the unhide wins by ordering —
//     the page's deferred pin lands after this restore, which is the
//     race the production code's deferral must win. If the element is
//     hidden again before the pass lands, the no-op-while-hidden
//     setter discards it, matching the browser.
//
// Only elements marked as scrollable by a test's geometry model are
// modeled: the seam is the `_scrollModel` marker the model installs
// next to its scrollTop/clientHeight overrides. An element whose
// scrollTop is the plain FakeElement field is invisible to the
// mechanism, so tests that never opt into the scroll model — every
// chat scroll test included — are unaffected.
//
// The hook wraps FakeElement.prototype's `hidden` accessor and
// `toggleAttribute` exactly once per process (the prototype is shared
// by every fake element and document).

const { FakeElement } = require("./harness-dom.js");

let installed = false;

// Whether `node` participates in the restoration model: the test's
// geometry model must have marked it with the `_scrollModel` seam.
function isModeled(node) {
  return Boolean(node && node._scrollModel);
}

// Walk the subtree rooted at `root` and record every modeled
// scrollable descendant's current position. Elements ALREADY under a
// hidden ancestor are skipped: their positions are invisible (the
// hidden-chain-aware getter reports 0) and their own hide/unhide
// cycles own their saved state — recording a 0 for them here would
// clobber it.
//
// The hide trigger is the `_hidden` FIELD, kept in sync with the
// `hidden` attribute on every production path (setHidden and the
// property setter both route through toggleAttribute, and the parser
// sets the field for a parsed `hidden`). A test that flips `_hidden`
// directly is outside the model by construction — the field is the
// single source of truth the model reads.
function isUnderHiddenAncestor(node) {
  let current = node && node.parentNode;
  while (current) {
    if (current._hidden) return true;
    current = current.parentNode;
  }
  return false;
}

function saveScrollPositions(root, out) {
  const top = root.scrollTop;
  if (isModeled(root) && !isUnderHiddenAncestor(root) && top > 0) {
    out.push({ node: root, top });
  }
  for (const child of root._children) {
    if (child instanceof FakeElement) saveScrollPositions(child, out);
  }
}

// Schedule one deferred restore pass. It re-applies each saved
// position through the element's real setter (the test's model
// clamps it to the restored extent; if the element is hidden again
// before the pass lands, the setter no-ops, matching the browser).
// The timer stands in for the browser's post-layout restore pass:
// like it, the write lands after the synchronous code of the toggles,
// never within it.
function runRestore(saved) {
  const timer = setTimeout(() => {
    for (const { node, top } of saved) {
      node.scrollTop = top;
    }
  }, 0);
  // Never hold the event loop open for a pending restore.
  if (typeof timer.unref === "function") timer.unref();
}

function installHiddenScrollRestore() {
  if (installed) return;
  installed = true;
  const proto = FakeElement.prototype;
  const originalToggle = proto.toggleAttribute;
  proto.toggleAttribute = function toggleAttribute(name, force) {
    if (name !== "hidden") {
      return originalToggle.call(this, name, force);
    }
    const on = force === undefined ? !this._hidden : Boolean(force);
    const was = this._hidden;
    let saved = null;
    if (on && !was) {
      // Hide: save the scrollable descendants' positions BEFORE the
      // element flips — the browser snapshots the subtree's visible
      // state as it goes display:none. The save replaces any
      // still-pending one on this element: the browser records the
      // position the subtree carries into the NEW hidden state (what
      // this save just captured), never an older save — otherwise the
      // stale pass would re-apply a superseded position.
      saved = [];
      saveScrollPositions(this, saved);
    }
    const result = originalToggle.call(this, name, force);
    if (saved) {
      if (saved.length) this._scrollRestoreSaved = saved;
    } else if (!on && was) {
      // Unhide: schedule the browser's restore pass on a deferred
      // turn.
      const saved = this._scrollRestoreSaved;
      this._scrollRestoreSaved = null;
      if (saved && saved.length) runRestore(saved);
    }
    return result;
  };
  Object.defineProperty(proto, "hidden", {
    configurable: true,
    get() { return this._hidden; },
    set(value) { this.toggleAttribute("hidden", value); },
  });
}

installHiddenScrollRestore();

module.exports = { installHiddenScrollRestore };