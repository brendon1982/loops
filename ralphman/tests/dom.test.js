"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): h(),
// renderList(), clear(), the message/scroll/text helpers, makeToggle()
// and setHidden().

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");

describe("dom.js", () => {
  let dom, ctx, h, renderList, clear, setTemplate;

  function setup() {
    ctx = loadClientModules();
    dom = buildDom('<body><div id="list"></div></body>');
    ctx.document = dom;
    h = ctx.h;
    renderList = ctx.renderList;
    clear = ctx.clear;
    setTemplate = ctx.setTemplate;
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

  describe("isAtBottom() / scrollBottom()", () => {
    function scrollNode(scrollHeight, clientHeight, scrollTop) {
      const node = h("div");
      node.scrollHeight = scrollHeight;
      node.clientHeight = clientHeight;
      node.scrollTop = scrollTop;
      return node;
    }

    it("is true at the bottom and within the 40px threshold", () => {
      setup();
      expect(ctx.isAtBottom(scrollNode(1000, 500, 500))).toBeTruthy();
      expect(ctx.isAtBottom(scrollNode(1000, 500, 460))).toBeTruthy();
    });

    it("is false beyond the 40px threshold", () => {
      setup();
      expect(ctx.isAtBottom(scrollNode(1000, 500, 459))).toBeFalsy();
      expect(ctx.isAtBottom(scrollNode(1000, 500, 0))).toBeFalsy();
    });

    it("scrollBottom pins the container to the bottom", () => {
      setup();
      const node = scrollNode(1000, 500, 0);
      ctx.scrollBottom(node);
      expect(node.scrollTop).toBe(1000);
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

  describe("makeToggle()", () => {
    it("starts collapsed and syncs aria-expanded on click", () => {
      setup();
      const trigger = h("button");
      const body = h("div");
      ctx.makeToggle(trigger, body);
      expect(body.hidden).toBe(true);
      expect(trigger.getAttribute("aria-expanded")).toBe("false");
      trigger.click();
      expect(body.hidden).toBe(false);
      expect(trigger.getAttribute("aria-expanded")).toBe("true");
      trigger.click();
      expect(body.hidden).toBe(true);
      expect(trigger.getAttribute("aria-expanded")).toBe("false");
    });

    it("honours the initial expanded state", () => {
      setup();
      const trigger = h("button");
      const body = h("div");
      ctx.makeToggle(trigger, body, { expanded: true });
      expect(body.hidden).toBe(false);
      expect(trigger.getAttribute("aria-expanded")).toBe("true");
    });

    it("calls onExpand only when the body becomes visible", () => {
      setup();
      let expands = 0;
      const trigger = h("button");
      const body = h("div");
      ctx.makeToggle(trigger, body, { onExpand: () => expands++ });
      trigger.click();
      expect(expands).toBe(1);
      trigger.click();
      expect(expands).toBe(1);
      trigger.click();
      expect(expands).toBe(2);
    });
  });

  describe("setHidden()", () => {
    it("shows and hides the node", () => {
      setup();
      const node = h("div");
      ctx.setHidden(node, true);
      expect(node.hidden).toBe(true);
      ctx.setHidden(node, false);
      expect(node.hidden).toBe(false);
    });

    it("coerces the argument to a boolean", () => {
      setup();
      const node = h("div");
      ctx.setHidden(node, undefined);
      expect(node.hidden).toBe(false);
      ctx.setHidden(node, 1);
      expect(node.hidden).toBe(true);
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

  describe("createSeqTracker()", () => {
    it("skips already-seen seqs and tracks the max", () => {
      setup();
      const tracker = ctx.createSeqTracker();
      expect(tracker.shouldProcess({ seq: 3 })).toBe(true);
      expect(tracker.shouldProcess({ seq: 3 })).toBe(false);
      expect(tracker.shouldProcess({ seq: 1 })).toBe(true);
      expect(tracker.lastSeq).toBe(3);
    });

    it("lets items without a seq through and resets", () => {
      setup();
      const tracker = ctx.createSeqTracker();
      expect(tracker.shouldProcess({})).toBe(true);
      tracker.shouldProcess({ seq: 7 });
      tracker.reset();
      expect(tracker.lastSeq).toBe(0);
      expect(tracker.shouldProcess({ seq: 7 })).toBe(true);
    });
  });

  describe("loadGuarded()", () => {
    it("applies the fetched data when the selection is current", async () => {
      setup();
      const applied = [];
      const result = await ctx.loadGuarded(
        async () => ({ value: 42 }),
        (data) => applied.push(data),
        () => false);
      expect(result).toBe(true);
      expect(applied).toEqual([{ value: 42 }]);
    });

    it("skips the apply when the selection went stale", async () => {
      setup();
      const applied = [];
      const result = await ctx.loadGuarded(
        async () => ({ value: 42 }),
        (data) => applied.push(data),
        () => true);
      expect(result).toBe(false);
      expect(applied).toEqual([]);
    });

    it("applies null on failure (the fallback path)", async () => {
      setup();
      const applied = [];
      const result = await ctx.loadGuarded(
        async () => { throw new Error("boom"); },
        (data) => applied.push(data),
        () => false);
      expect(result).toBe(true);
      expect(applied).toEqual([null]);
    });

    it("routes failures to onError instead of the fallback apply", async () => {
      setup();
      const applied = [];
      const errors = [];
      const result = await ctx.loadGuarded(
        async () => { throw new Error("boom"); },
        (data) => applied.push(data),
        () => false,
        (err) => errors.push(err.message));
      expect(result).toBe(true);
      expect(applied).toEqual([]);
      expect(errors).toEqual(["boom"]);
    });

    it("skips both apply and onError when the failure is stale", async () => {
      setup();
      const applied = [];
      const errors = [];
      const result = await ctx.loadGuarded(
        async () => { throw new Error("boom"); },
        (data) => applied.push(data),
        () => true,
        (err) => errors.push(err.message));
      expect(result).toBe(false);
      expect(applied).toEqual([]);
      expect(errors).toEqual([]);
    });
  });
});

run();