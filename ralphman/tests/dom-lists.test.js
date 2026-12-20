"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): keyed list rendering.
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

describe("dom.js keyed list rendering", () => {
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



describe("renderListInto()", () => {
  // Two containers, items placed by containerOf. The node label is the
  // item's label; update() mutates it in place.
  function setupTwoLists() {
    setup();
    const second = h("div");
    dom.body.appendChild(second);
    return { first: dom.getElementById("list"), second };
  }
  function multiItemBuilder(item) {
    const node = h("li", { text: item.label });
    return {
      key: item.id,
      node,
      update(next) { node.textContent = next.label; },
    };
  }
  const multiKeyFn = (item) => item.id;
  const inFirst = (item) => (item.where === "first" ? lists.first : lists.second);
  let lists;

  it("places items into their containerOf container", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "first" },
      { id: "b", label: "B", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    expect(lists.first.children).toHaveLength(1);
    expect(lists.second.children).toHaveLength(1);
    expect(lists.first.textContent).toBe("A");
    expect(lists.second.textContent).toBe("B");
  });

  it("moves a node between containers, keeping its identity", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "first" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    const node = lists.first.children[0];
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A2", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    expect(lists.first.children).toHaveLength(0);
    expect(lists.second.children).toHaveLength(1);
    expect(lists.second.children[0]).toBe(node);
    expect(lists.second.textContent).toBe("A2");
  });

  it("removes stale keys from whichever container parents them", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "first" },
      { id: "b", label: "B", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    ctx.renderListInto([lists.first, lists.second], [
      { id: "b", label: "B", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    expect(lists.first.children).toHaveLength(0);
    expect(lists.second.children).toHaveLength(1);
    expect(lists.second.textContent).toBe("B");
  });

  it("preserves anchor ordering within each container", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "first" },
      { id: "b", label: "B", where: "first" },
      { id: "c", label: "C", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    const a = lists.first.children[0];
    const b = lists.first.children[1];
    // Reverse the first container's order; the second is untouched.
    ctx.renderListInto([lists.first, lists.second], [
      { id: "b", label: "B", where: "first" },
      { id: "a", label: "A", where: "first" },
      { id: "c", label: "C", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    expect(lists.first.children[0]).toBe(b);
    expect(lists.first.children[1]).toBe(a);
    expect(lists.first.textContent).toBe("BA");
    expect(lists.second.children[0]).toBe(lists.second.children[0]);
    expect(lists.second.textContent).toBe("C");
  });

  it("calls update on existing keys instead of rebuilding", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "first" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    const node = lists.first.children[0];
    let built = 0;
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A2", where: "first" },
    ], multiKeyFn, (item) => { built++; return multiItemBuilder(item); }, inFirst);
    expect(built).toBe(0);
    expect(lists.first.children[0]).toBe(node);
    expect(lists.first.textContent).toBe("A2");
  });

  it("calls update with the item's args array spread when present", () => {
    lists = setupTwoLists();
    const recorded = [];
    const argBuilder = (item) => ({
      key: item.id,
      node: h("li", { text: item.label }),
      update(...args) { recorded.push(args); },
    });
    // First render builds the node; the second render must call the
    // stamped update with the args spread, not the item itself.
    ctx.renderListInto([lists.first, lists.second], [
      { id: "z", label: "Z", where: "first", args: ["Z", "first"] },
    ], multiKeyFn, argBuilder, inFirst);
    ctx.renderListInto([lists.first, lists.second], [
      { id: "z", label: "Z2", where: "first", args: ["Z2", "first"] },
    ], multiKeyFn, argBuilder, inFirst);
    expect(recorded).toEqual([["Z2", "first"]]);
  });

  it("calls update with the item itself when no args are given", () => {
    lists = setupTwoLists();
    const recorded = [];
    const plainBuilder = (item) => ({
      key: item.id,
      node: h("li", { text: item.label }),
      update(...args) { recorded.push(args); },
    });
    ctx.renderListInto([lists.first, lists.second], [
      { id: "z", label: "Z", where: "first" },
    ], multiKeyFn, plainBuilder, inFirst);
    ctx.renderListInto([lists.first, lists.second], [
      { id: "z", label: "Z2", where: "first" },
    ], multiKeyFn, plainBuilder, inFirst);
    expect(recorded).toHaveLength(1);
    expect(recorded[0]).toHaveLength(1);
    expect(recorded[0][0].label).toBe("Z2");
  });

  it("skips items whose containerOf returns nothing (node not placed)", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "nowhere" },
    ], multiKeyFn, multiItemBuilder,
    (item) => (item.where === "first" ? lists.first : null));
    expect(lists.first.children).toHaveLength(0);
    expect(lists.second.children).toHaveLength(0);
  });

  it("handles an empty item list (empties every container)", () => {
    lists = setupTwoLists();
    ctx.renderListInto([lists.first, lists.second], [
      { id: "a", label: "A", where: "first" },
      { id: "b", label: "B", where: "second" },
    ], multiKeyFn, multiItemBuilder, inFirst);
    ctx.renderListInto([lists.first, lists.second], [], multiKeyFn, multiItemBuilder, inFirst);
    expect(lists.first.children).toHaveLength(0);
    expect(lists.second.children).toHaveLength(0);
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
