"use strict";

// Browser-faithful array-like collections for the DOM shim: the shapes
// returned by `.children` (HTMLCollection), querySelectorAll and the
// getElementsByTagName/getElementsByClassName family (NodeList).
//
// A real HTMLCollection has `length`, numeric index access, `item()`,
// `namedItem()` and iteration — but NO array prototype methods. Code
// that calls `.find`/`.map`/`.filter` on `.children` throws TypeError
// in every browser; the shim used to hand out a real Array there, so
// such code passed under the shim and blew up in production. Both
// collection classes here reproduce the browser's method surface:
// anything that is not part of the real collection API is `undefined`,
// so calling it throws — exactly like the browser.
//
// `element.children` is a LIVE view (a real HTMLCollection reflects the
// tree at read time): a Proxy over the element whose index reads,
// length and item() resolve through the current element children.
// NodeList results (querySelectorAll and friends) are snapshots: the
// same hidden-method-surface proxy over a frozen result array.

const { NODE_TYPE } = require("./dom-shim-core.js");

// Shared Proxy plumbing: numeric index reads, length, item(), namedItem()
// and Symbol.iterator resolve through the `view()` function; every other
// property (array methods included) is undefined, so it behaves like the
// browser's collection, not like an array.
function makeCollectionProxy(view) {
  const arr = view();
  return new Proxy(
    // The target supplies own keys for enumeration/spread; every read
    // still goes through the traps below.
    arr, {
    get(target, prop) {
      if (prop === "__view") return view; // staleness/debug hook
      // Symbol.iterator resolves to the real array's iterator function
      // (for-of/spread call it with the collection as `this`, so the
      // view is read at iteration time, not bound to a stale array).
      if (prop === Symbol.iterator) return Array.prototype[Symbol.iterator];
      if (prop === "length") return view().length;
      if (typeof prop === "string" && /^\d+$/.test(prop)) {
        return view()[Number(prop)];
      }
      if (prop === "item") return (i) => view()[i] || null;
      if (prop === "namedItem") {
        return (name) => view().find((c) => c.getAttribute("id") === name) || null;
      }
      // Not part of the real collection API: undefined, so calling it
      // throws TypeError just like in the browser.
      return undefined;
    },
    ownKeys(target) {
      // Enumerate the view's own string keys (indices); the invariants
      // hold because the target IS the current view array.
      return Reflect.ownKeys(view());
    },
    getOwnPropertyDescriptor(target, prop) {
      return Reflect.getOwnPropertyDescriptor(view(), prop);
    },
  });
}

// The live element-only view behind `element.children`.
function makeHTMLCollection(element) {
  return makeCollectionProxy(() =>
    element._childNodes.filter((c) => c._nodeType === NODE_TYPE.ELEMENT));
}

// A snapshot NodeList (querySelectorAll / getElementsByTagName*).
function makeNodeList(items) {
  const snapshot = items.slice();
  return makeCollectionProxy(() => snapshot);
}

module.exports = { makeHTMLCollection, makeNodeList };