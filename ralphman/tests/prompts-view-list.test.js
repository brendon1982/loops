"use strict";

// Tests for the Prompts screen's left column: the kind list rows and
// their base-status chips. Shared boot/fixtures live in
// prompts-view-test-helpers.js.

const { describe, it, expect, run } = require("./harness.js");
const H = require("./prompts-view-test-helpers.js");

describe("Prompts screen: kind list", () => {
  let dom, ctx, mod, fetchCalls, settle;

  async function boot() {
    const h = H.setup(null);
    dom = h.dom; ctx = h.ctx; mod = h.mod; fetchCalls = h.fetchCalls;
    settle = h.settle;
    await settle();
  }

  // The base chip (a .prompts-chip that is not the stale chip) of one
  // rendered kind row.
  function baseChipOf(row) {
    return row.querySelectorAll(".prompts-chip")
      .find((chip) => !chip.hasClass("prompts-chip-stale")) || null;
  }

  function rowFor(name) {
    return H.kindRows().find((row) =>
      row.querySelector(".prompts-kind-name").textContent === name);
  }

  it("renders one row per catalog kind, in catalog order", async () => {
    await boot();
    const names = H.kindRows().map((row) =>
      row.querySelector(".prompts-kind-name").textContent);
    expect(names).toEqual(["Chat turn", "Loop iteration",
      "Subagent run", "Classifier / title"]);
    expect(H.kindRows()[0].hasClass("selected")).toBeTruthy();
    // The shared selectable-list pattern: each row is an li holding a
    // real button.item-button with an .item-stack inside.
    for (const row of H.kindRows()) {
      const button = row.querySelector("button.item-button");
      expect(button).toBeTruthy();
      expect(button.querySelector(".item-stack")).toBeTruthy();
    }
  });

  // Layout hook, not pixels: the fake DOM ignores CSS, so the
  // one-row-per-line stack (lists.css `.prompts-view .container-well
  // .item-list { display: block; }`) cannot be asserted here. What IS
  // assertable is the structural contract the override selects on: the
  // kind list sits inside a .container-well that lives under the
  // .prompts-view root. Break either and the well falls back to the
  // shared wrapping grid (two-up cards).
  it("stacks one row per line: the kind list sits in a well under .prompts-view", async () => {
    await boot();
    const list = dom.getElementById("prompts-kind-list");
    expect(list.hasClass("item-list")).toBeTruthy();
    const well = list.parentNode;
    expect(well.hasClass("container-well")).toBeTruthy();
    // The well's parent is the panel, not the view root; the CSS rule is
    // a descendant selector, so any ancestor carrying .prompts-view is
    // the one that matters.
    let viewRoot = null;
    for (let node = well.parentNode; node; node = node.parentNode) {
      if (node.hasClass && node.hasClass("prompts-view")) {
        viewRoot = node;
        break;
      }
    }
    expect(viewRoot).toBeTruthy();
    expect(viewRoot.getAttribute("id")).toBe("prompts-view");
  });

  it("chips configured bases amber and builder-only kinds have none", async () => {
    await boot();
    const chatChip = baseChipOf(rowFor("Chat turn"));
    expect(chatChip.textContent).toBe("base: setting");
    expect(chatChip.hasClass("prompts-chip-custom")).toBeTruthy();
    const loopChip = baseChipOf(rowFor("Loop iteration"));
    expect(loopChip.textContent).toBe("base: setting");
    expect(loopChip.hasClass("prompts-chip-custom")).toBeTruthy();
    // Kinds whose base is built entirely by their builder render no
    // base chip at all.
    for (const name of ["Subagent run", "Classifier / title"]) {
      expect(rowFor(name).querySelector(".prompts-chip")).toBe(null);
    }
  });

  it("a default-resolved base renders the neutral chip", async () => {
    H.setup([{ method: "GET", url: "/api/prompts",
      body: { kinds: { chat: { sections: [],
        base: { source: "default", configured: false,
          chars: 0, stale: false }, total_chars: 0, joined_chars: 0 } } } }]);
    await settle();
    const chip = baseChipOf(H.kindRows()[0]);
    expect(chip.textContent).toBe("base: default");
    expect(chip.hasClass("prompts-chip-default")).toBeTruthy();
  });

  it("a known-stale configured base renders a distinct stale chip", async () => {
    H.setup([{ method: "GET", url: "/api/prompts",
      body: { kinds: { loop: { sections: [],
        base: { source: "setting", configured: true, chars: 60,
          stale: true },
        total_chars: 0, joined_chars: 0 } } } }]);
    await settle();
    const chips = H.kindRows()[0].querySelectorAll(".prompts-chip");
    const stale = chips.find((chip) => chip.hasClass("prompts-chip-stale"));
    expect(stale).toBeTruthy();
    expect(stale.textContent).toBe("stale");
  });

  it("clicking a kind row's button selects it; the hash stays untouched", async () => {
    await boot();
    rowFor("Loop iteration").querySelector("button.item-button").click();
    expect(mod.state.selected).toBe("loop");
    // Selection is purely in-memory: nothing is written to the URL.
    expect(ctx.location.hash || "").toBe("");
    expect(dom.getElementById("prompts-detail-title").textContent)
      .toBe("Loop iteration");
    // The selected row carries the selected class.
    expect(rowFor("Loop iteration").hasClass("selected")).toBeTruthy();
    expect(rowFor("Chat turn").hasClass("selected")).toBeFalsy();
    // Switching back moves the selection again (no hash involved).
    rowFor("Chat turn").querySelector("button.item-button").click();
    expect(mod.state.selected).toBe("chat");
    expect(ctx.location.hash || "").toBe("");
  });

  it("a stale URL hash is ignored on show", async () => {
    const h = H.setup(null);
    dom = h.dom; ctx = h.ctx; mod = h.mod; fetchCalls = h.fetchCalls;
    settle = h.settle;
    ctx.location.hash = "#prompts/loop";
    mod.wire();
    mod.onShow();
    await settle();
    // The first catalog load selects the first kind regardless of the
    // hash: the view reads nothing from the URL.
    expect(mod.state.selected).toBe("chat");
    expect(rowFor("Chat turn").hasClass("selected")).toBeTruthy();
  });

  it("Refresh refetches the catalog and keeps the selection", async () => {
    await boot();
    rowFor("Loop iteration").querySelector("button.item-button").click();
    dom.getElementById("btn-refresh-prompts").click();
    await settle();
    const catalogCalls = fetchCalls.calls
      .filter((c) => c.url === "/api/prompts");
    expect(catalogCalls).toHaveLength(2);
    expect(mod.state.selected).toBe("loop");
    // The generated-at meta line is stamped.
    expect(dom.getElementById("prompts-generated").textContent).toBeTruthy();
  });
});

run();
