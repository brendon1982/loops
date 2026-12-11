"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): h(),
// renderList() and clear().

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");

describe("dom.js", () => {
  let dom, ctx, h, renderList, clear;

  function setup() {
    ctx = loadClientModules();
    dom = buildDom('<body><div id="list"></div></body>');
    ctx.document = dom;
    h = ctx.h;
    renderList = ctx.renderList;
    clear = ctx.clear;
  }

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
  });

  describe("renderList()", () => {
    // A trivial keyed list of <li> items with a mutable label.
    function itemBuilder(item) {
      const node = h("li", { text: item.label });
      return {
        key: item.id,
        node,
        update(next) { node.textContent = next.label; },
      };
    }
    const keyFn = (item) => item.id;

    it("renders the first pass", () => {
      setup();
      const list = dom.getElementById("list");
      renderList(list, [{ id: "a", label: "A" }, { id: "b", label: "B" }], keyFn, itemBuilder);
      expect(list.children).toHaveLength(2);
      expect(list.textContent).toBe("AB");
    });

    it("reuses nodes on the second render (identity preserved)", () => {
      setup();
      const list = dom.getElementById("list");
      const items = [{ id: "a", label: "A" }, { id: "b", label: "B" }];
      renderList(list, items, keyFn, itemBuilder);
      const first = list.children[0];
      const second = list.children[1];
      renderList(list, [{ id: "a", label: "A2" }, { id: "b", label: "B2" }], keyFn, itemBuilder);
      expect(list.children[0]).toBe(first);
      expect(list.children[1]).toBe(second);
      expect(list.textContent).toBe("A2B2");
    });

    it("appends new keys", () => {
      setup();
      const list = dom.getElementById("list");
      renderList(list, [{ id: "a", label: "A" }], keyFn, itemBuilder);
      const first = list.children[0];
      renderList(list, [{ id: "a", label: "A" }, { id: "b", label: "B" }], keyFn, itemBuilder);
      expect(list.children).toHaveLength(2);
      expect(list.children[0]).toBe(first);
      expect(list.textContent).toBe("AB");
    });

    it("removes stale keys", () => {
      setup();
      const list = dom.getElementById("list");
      renderList(list, [{ id: "a", label: "A" }, { id: "b", label: "B" }], keyFn, itemBuilder);
      const last = list.children[1];
      renderList(list, [{ id: "a", label: "A" }], keyFn, itemBuilder);
      expect(list.children).toHaveLength(1);
      expect(list.children[0]).not.toBe(last);
      expect(list.textContent).toBe("A");
    });

    it("reorders without rebuilding", () => {
      setup();
      const list = dom.getElementById("list");
      renderList(list, [{ id: "a", label: "A" }, { id: "b", label: "B" }], keyFn, itemBuilder);
      const a = list.children[0];
      const b = list.children[1];
      renderList(list, [{ id: "b", label: "B" }, { id: "a", label: "A" }], keyFn, itemBuilder);
      expect(list.children[0]).toBe(b);
      expect(list.children[1]).toBe(a);
      expect(list.textContent).toBe("BA");
    });

    it("handles an empty list (removes everything)", () => {
      setup();
      const list = dom.getElementById("list");
      renderList(list, [{ id: "a", label: "A" }], keyFn, itemBuilder);
      renderList(list, [], keyFn, itemBuilder);
      expect(list.children).toHaveLength(0);
      expect(list.textContent).toBe("");
    });

    it("handles an empty first render", () => {
      setup();
      const list = dom.getElementById("list");
      renderList(list, [], keyFn, itemBuilder);
      expect(list.children).toHaveLength(0);
    });
  });

  describe("clear()", () => {
    it("removes all children", () => {
      setup();
      const list = dom.getElementById("list");
      list.appendChild(h("span", { text: "one" }));
      list.appendChild(h("span", { text: "two" }));
      clear(list);
      expect(list.children).toHaveLength(0);
      expect(list.textContent).toBe("");
    });

    it("is a no-op on an empty container", () => {
      setup();
      const list = dom.getElementById("list");
      clear(list);
      expect(list.children).toHaveLength(0);
    });
  });
});

run();