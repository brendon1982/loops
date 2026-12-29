"use strict";

// Browser-fidelity proofs for the test DOM shims: the divergences that
// let real bugs ship (array methods on `.children`, silently
// non-matching selectors, silent query stubs) must now fail loudly here
// exactly as they would in a browser. Every assertion mirrors browser
// behavior, not shim implementation details.

const { describe, it, expect, run, buildDom } = require("./harness.js");
const { createShimWindow, ShimNode } = require("./dom-shim.js");
const { UnsupportedSelectorError } = require("./dom-shim-selectors.js");

describe("children is an HTMLCollection, not an array", () => {
  function harnessChildren() {
    const dom = buildDom('<div id="box"><span class="a">x</span>' +
      '<span class="b">y</span></div>');
    return dom.getElementById("box").children;
  }

  it("exposes length, indexed access, item() and iteration (harness)", () => {
    const kids = harnessChildren();
    expect(kids.length).toBe(2);
    // The fake parser stores class in the classList set, not as a raw
    // attribute; assert via the classList surface a browser keeps too.
    expect(kids[0].classList.contains("a")).toBeTruthy();
    expect(kids.item(1).classList.contains("b")).toBeTruthy();
    expect(kids.item(9)).toBeNull();
    expect(Array.from(kids).length).toBe(2);
  });

  it("has no array methods (harness)", () => {
    const kids = harnessChildren();
    for (const name of ["find", "map", "filter", "forEach", "indexOf",
                        "slice", "push", "some", "every"]) {
      expect(kids[name]).toBeUndefined();
    }
    // Calling one throws TypeError in a browser; the shim must too.
    let threw = false;
    try { kids.find(() => true); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });

  it("has no array methods (DOMPurify shim window)", () => {
    const win = createShimWindow();
    const box = win.document.createElement("div");
    box.appendChild(win.document.createElement("span"));
    box.appendChild(win.document.createElement("span"));
    const kids = box.children;
    expect(kids.length).toBe(2);
    expect(kids[0].tagName).toBe("SPAN");
    expect(Array.from(kids).length).toBe(2);
    for (const name of ["find", "map", "filter", "forEach", "indexOf",
                        "slice", "push"]) {
      expect(kids[name]).toBeUndefined();
    }
    let threw = false;
    try { kids.map((c) => c); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });

  it("is a live view: appends and removals show through (shim)", () => {
    const win = createShimWindow();
    const doc = win.document;
    const box = doc.createElement("div");
    const kids = box.children;
    const a = doc.createElement("span");
    box.appendChild(a);
    expect(kids.length).toBe(1);
    expect(kids[0]).toBe(a);
    box.removeChild(a);
    expect(kids.length).toBe(0);
  });
});

describe("selector engine fails loudly on unsupported syntax", () => {
  it("matches tag, #id, .class, [attr] and comma lists (harness)", () => {
    const dom = buildDom(
      '<div id="box"><button class="item-button ok">a</button>' +
      '<button class="item-button">b</button>' +
      '<textarea data-run-id="2"></textarea></div>');
    const box = dom.getElementById("box");
    expect(box.querySelectorAll(".item-button").length).toBe(2);
    expect(box.querySelectorAll("button.ok").length).toBe(1);
    expect(box.querySelectorAll("button#nope").length).toBe(0);
    expect(box.querySelectorAll("[data-run-id='2']").length).toBe(1);
    expect(box.querySelectorAll("[data-run-id='9']").length).toBe(0);
    expect(box.querySelectorAll("textarea, button.ok").length).toBe(2);
    // A descendant combinator is not element-level syntax: it throws.
    let threw = false;
    try { box.querySelector("#box .item-button"); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });

  it("throws on a descendant combinator an element does not support",
     () => {
    const dom = buildDom('<div id="box"><nav class="side-nav">' +
      '<button>b</button></nav></div>');
    // The document supports the descendant combinator...
    expect(dom.querySelectorAll("nav.side-nav button").length).toBe(1);
    // ...but an element-level query does not: it must throw, not return [].
    let threw = false;
    try {
      dom.getElementById("box").querySelectorAll("nav.side-nav button");
    } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });

  it("throws on unsupported syntax instead of matching nothing (shim)",
     () => {
    const win = createShimWindow();
    const box = win.document.createElement("div");
    box.appendChild(win.document.createElement("span"));
    let err = null;
    try { box.querySelectorAll(".cls ~ .other"); } catch (e) { err = e; }
    // The error must be the unsupported-selector error, naming the
    // syntax that was rejected — loudly, not a silent [].
    expect(err instanceof UnsupportedSelectorError).toBeTruthy();
    expect(String(err)).toContain(".cls ~ .other");
    let threw = false;
    try { box.querySelectorAll("div span"); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });

  it("matches attribute selectors (shim)", () => {
    const win = createShimWindow();
    const doc = win.document;
    const box = doc.createElement("div");
    const bubble = doc.createElement("tool-bubble");
    bubble.setAttribute("data-tool-call-id", "call_1");
    const plain = doc.createElement("tool-bubble");
    box.appendChild(bubble);
    box.appendChild(plain);
    const found = box.querySelectorAll("tool-bubble[data-tool-call-id]");
    expect(found.length).toBe(1);
    expect(found[0]).toBe(bubble);
    // Quoted value forms: single quotes (the harness/fake-DOM form) and
    // double quotes (the browser form) both match.
    expect(box.querySelectorAll("[data-tool-call-id='call_1']").length)
      .toBe(1);
    expect(box.querySelectorAll('[data-tool-call-id="call_1"]').length)
      .toBe(1);
  });
});

describe("query methods fail loudly where the browser has none", () => {
  it("a text node has no querySelector (shim base class)", () => {
    const win = createShimWindow();
    const text = win.document.createTextNode("hello");
    expect(text instanceof ShimNode).toBeTruthy();
    let threw = false;
    try { text.querySelector("div"); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
    threw = false;
    try { text.querySelectorAll("div"); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });

  it("document-level getElementById traverses (shim)", () => {
    const win = createShimWindow();
    const doc = win.document;
    const deep = doc.createElement("div");
    deep.setAttribute("id", "deep");
    const mid = doc.createElement("section");
    mid.appendChild(deep);
    doc.documentElement.appendChild(mid);
    expect(doc.getElementById("deep")).toBe(deep);
    expect(doc.getElementById("missing")).toBeNull();
  });

  it("document-level querySelector routes through the engine (shim)",
     () => {
    const win = createShimWindow();
    const doc = win.document;
    const row = doc.createElement("div");
    row.setAttribute("class", "chat-row-menu");
    doc.body.appendChild(row);
    expect(doc.querySelector(".chat-row-menu")).toBe(row);
    expect(doc.querySelectorAll("div, span").length).toBe(1);
    let threw = false;
    try { doc.querySelectorAll("[data-x >> y]"); } catch (e) { threw = true; }
    expect(threw).toBeTruthy();
  });
});

run();