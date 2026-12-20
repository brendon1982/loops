"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): element building and rendering.
// Split from the former monolithic dom.test.js by area; shared boot
// fixtures live in dom-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, run } = require("./harness.js");
const helpers = require("./dom-test-helpers.js");

// Per-boot handles; setup() fills them so the test bodies keep the
// exact names from the monolith.
let dom, ctx, h, renderList, clear, setTemplate;

function setup() {
  const got = helpers.setupDom();
  dom = got.dom; ctx = got.ctx; h = got.h;
  renderList = got.renderList; clear = got.clear; setTemplate = got.setTemplate;
}

describe("dom.js element building and rendering", () => {
describe("h()", () => {
  it("creates an element with class, text and hidden props", () => {
    setup();
    const el = h("div", { class: "card wide", text: "hello", hidden: true });
    expect(el.tagName).toBe("DIV");
    expect(el.hasClass("card")).toBeTruthy();
    expect(el.hasClass("wide")).toBeTruthy();
    expect(el.textContent).toBe("hello");
    expect(el.hidden).toBe(true);
  });

  it("copies dataset entries onto the element", () => {
    setup();
    const el = h("div", { dataset: { runId: "7", state: "done" } });
    expect(el.dataset.runId).toBe("7");
    expect(el.dataset.state).toBe("done");
  });

  it("wires on handlers with addEventListener", () => {
    setup();
    let clicked = 0;
    const el = h("button", { on: { click: () => clicked++ } });
    el.click();
    expect(clicked).toBe(1);
  });

  it("sets any other prop as a property on the element", () => {
    setup();
    const el = h("div", { draggable: true });
    expect(el.draggable).toBe(true);
    const input = h("input", { type: "button", disabled: true, value: "go" });
    expect(input.type).toBe("button");
    expect(input.disabled).toBe(true);
    expect(input.value).toBe("go");
  });

  it("appends node and string children (strings become text nodes)", () => {
    setup();
    const child = h("span", { text: "a" });
    const el = h("div", null, "x", child, "y");
    expect(el.children).toHaveLength(3);
    expect(el.children[0].tagName).toBe("#TEXT");
    expect(el.children[1]).toBe(child);
    expect(el.textContent).toBe("xay");
  });

  it("works without props or children", () => {
    setup();
    const el = h("div");
    expect(el.tagName).toBe("DIV");
    expect(el.children).toHaveLength(0);
  });

  it("skips and logs a non-Node child instead of throwing", () => {
    setup();
    const good = h("span", { text: "a" });
    const errors = [];
    const realError = console.error;
    console.error = (...args) => { errors.push(args); };
    let el;
    try {
      // A builder that returned a plain object (or a string object)
      // on an unexpected payload shape must not reach appendChild:
      // the browser would throw a DOMException there. h() skips the
      // bad child and logs instead.
      el = h("div", null, "x", { not: "a node" }, good, "y");
    } finally {
      console.error = realError;
    }
    // No throw, the bad child skipped, the good ones kept.
    expect(el.children).toHaveLength(3);
    expect(el.children[0].tagName).toBe("#TEXT");
    expect(el.children[1]).toBe(good);
    expect(el.children[2].tagName).toBe("#TEXT");
    expect(el.textContent).toBe("xay");
    // The skip was logged with a context string naming the tag.
    expect(errors).toHaveLength(1);
    expect(String(errors[0][0])).toContain("[board] h() child");
    expect(String(errors[0][1].message)).toContain("<div>");
  });

  it("still appends null and undefined children silently", () => {
    setup();
    const errors = [];
    const realError = console.error;
    console.error = (...args) => { errors.push(args); };
    let el;
    try {
      el = h("div", null, null, undefined, h("span", { text: "a" }));
    } finally {
      console.error = realError;
    }
    expect(el.children).toHaveLength(1);
    expect(el.textContent).toBe("a");
    expect(errors).toHaveLength(0);
  });
});



describe("isNode() / logClientError()", () => {
  it("isNode accepts fake DOM nodes and rejects plain values", () => {
    setup();
    expect(ctx.isNode(h("div"))).toBeTruthy();
    expect(ctx.isNode(dom.createTextNode("t"))).toBeTruthy();
    expect(ctx.isNode(null)).toBeFalsy();
    expect(ctx.isNode(undefined)).toBeFalsy();
    expect(ctx.isNode("text")).toBeFalsy();
    expect(ctx.isNode({})).toBeFalsy();
    expect(ctx.isNode(42)).toBeFalsy();
  });

  it("logClientError prefixes the context and passes the error through", () => {
    setup();
    const errors = [];
    const realError = console.error;
    console.error = (...args) => { errors.push(args); };
    const err = new Error("boom");
    try {
      ctx.logClientError("board refresh", err);
    } finally {
      console.error = realError;
    }
    expect(errors).toHaveLength(1);
    expect(errors[0][0]).toBe("[board] board refresh");
    expect(errors[0][1]).toBe(err);
  });
});



describe("domSetMessage()", () => {
  it("sets the text and adds the severity class", () => {
    setup();
    const node = h("div");
    ctx.domSetMessage(node, "boom", "error");
    expect(node.textContent).toBe("boom");
    expect(node.hasClass("error")).toBeTruthy();
  });

  it("adds the warning class for severity 'warning'", () => {
    setup();
    const node = h("div");
    ctx.domSetMessage(node, "careful", "warning");
    expect(node.hasClass("warning")).toBeTruthy();
    expect(node.hasClass("error")).toBeFalsy();
  });

  it("removes a stale severity class when the next call has none", () => {
    setup();
    const node = h("div");
    ctx.domSetMessage(node, "boom", "error");
    ctx.domSetMessage(node, "fine");
    expect(node.textContent).toBe("fine");
    expect(node.hasClass("error")).toBeFalsy();
  });

  it("replaces an error class with a warning class", () => {
    setup();
    const node = h("div");
    ctx.domSetMessage(node, "boom", "error");
    ctx.domSetMessage(node, "careful", "warning");
    expect(node.hasClass("error")).toBeFalsy();
    expect(node.hasClass("warning")).toBeTruthy();
  });

  it("ignores unknown severities and empty text", () => {
    setup();
    const node = h("div");
    ctx.domSetMessage(node, "", "fatal");
    expect(node.textContent).toBe("");
    expect(node.hasClass("fatal")).toBeFalsy();
  });
});



describe("textNode() / renderEmpty()", () => {
  it("textNode builds a <pre> with class and text", () => {
    setup();
    const node = ctx.textNode("board-history-empty", "No history yet.");
    expect(node.tagName).toBe("PRE");
    expect(node.hasClass("board-history-empty")).toBeTruthy();
    expect(node.textContent).toBe("No history yet.");
  });

  it("renderEmpty wipes the container and appends the placeholder", () => {
    setup();
    const list = dom.getElementById("list");
    list.appendChild(h("span", { text: "stale" }));
    ctx.renderEmpty(list, "board-history-empty", "Nothing here.");
    expect(list.children).toHaveLength(1);
    expect(list.children[0].tagName).toBe("PRE");
    expect(list.children[0].hasClass("board-history-empty")).toBeTruthy();
    expect(list.textContent).toBe("Nothing here.");
  });

  it("renderEmptyItem wipes the container and appends an <li> placeholder", () => {
    setup();
    const list = dom.getElementById("list");
    list.appendChild(h("span", { text: "stale" }));
    ctx.renderEmptyItem(list, "empty", "No chats yet.");
    expect(list.children).toHaveLength(1);
    expect(list.children[0].tagName).toBe("LI");
    expect(list.children[0].hasClass("empty")).toBeTruthy();
    expect(list.textContent).toBe("No chats yet.");
  });

  it("renderEmptyItem applies a full class list", () => {
    setup();
    const list = dom.getElementById("list");
    ctx.renderEmptyItem(list, "empty error", "Boom.");
    const li = list.children[0];
    expect(li.hasClass("empty")).toBeTruthy();
    expect(li.hasClass("error")).toBeTruthy();
    expect(li.textContent).toBe("Boom.");
  });
});



describe("setTemplate()", () => {
  it("seeds a shadow root with the template markup", () => {
    setup();
    const host = h("confirm-dialog");
    const root = host.attachShadow({ mode: "open" });
    setTemplate(root, '<div class="box"><p>hi</p></div>');
    expect(root.children).toHaveLength(1);
    expect(root.querySelector(".box")).toBeTruthy();
    expect(root.querySelector("p").textContent).toBe("hi");
  });

  it("replaces previous content", () => {
    setup();
    const host = h("confirm-dialog");
    const root = host.attachShadow({ mode: "open" });
    setTemplate(root, "<span>old</span>");
    setTemplate(root, "<span>new</span>");
    expect(root.children).toHaveLength(1);
    expect(root.querySelector("span").textContent).toBe("new");
  });
});

});

run();
