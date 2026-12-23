"use strict";

// Tests for the Prompts screen's left column: the kind list rows,
// their base-status chips, the filter, and the deep-linkable
// selection (URL hash). Shared boot/fixtures live in
// prompts-view-test-helpers.js.

const { describe, it, expect, run } = require("./harness.js");
const H = require("./prompts-view-test-helpers.js");

describe("Prompts screen: kind list", () => {
  let dom, ctx, mod, fetchCalls, settle;

  async function boot(opts) {
    const h = H.setup(null, opts);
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
      "Subagent run", "Classifier / title", "Ask-agent message"]);
    expect(H.kindRows()[0].hasClass("selected")).toBeTruthy();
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
    for (const name of ["Subagent run", "Classifier / title",
      "Ask-agent message"]) {
      expect(rowFor(name).querySelector(".prompts-chip")).toBe(null);
    }
  });

  it("a default-resolved base renders the neutral chip", async () => {
    H.setup([{ method: "GET", url: "/api/prompts",
      body: { kinds: { chat: { sections: [],
        cascade: { source: "default", configured: false,
          chars: 0, stale: false }, total_chars: 0, joined_chars: 0 } } } }]);
    await settle();
    const chip = baseChipOf(H.kindRows()[0]);
    expect(chip.textContent).toBe("base: default");
    expect(chip.hasClass("prompts-chip-default")).toBeTruthy();
  });

  it("a known-stale configured base renders a distinct stale chip", async () => {
    H.setup([{ method: "GET", url: "/api/prompts",
      body: { kinds: { loop: { sections: [],
        cascade: { layers: [
          { name: "setting", source: "loopPrompt setting",
            present: true, chars: 60 },
          { name: "default", source: "shared.prompts.DEFAULT_PROMPT",
            chars: 200 }], winning: "setting", stale: true },
        total_chars: 0, joined_chars: 0 } } } }]);
    await settle();
    const chips = H.kindRows()[0].querySelectorAll(".prompts-chip");
    const stale = chips.find((chip) => chip.hasClass("prompts-chip-stale"));
    expect(stale).toBeTruthy();
    expect(stale.textContent).toBe("stale");
  });

  it("the filter narrows the list and Escape clears it", async () => {
    await boot();
    const filter = dom.getElementById("prompts-filter");
    filter.value = "loop";
    filter.dispatchEvent({ type: "input" });
    const names = H.kindRows().map((row) =>
      row.querySelector(".prompts-kind-name").textContent);
    expect(names).toEqual(["Loop iteration"]);
    expect(dom.getElementById("prompts-filter-count").textContent)
      .toBe("1 of 5 kinds");
    // No matching kind: the empty placeholder explains the filter.
    filter.value = "zzz";
    filter.dispatchEvent({ type: "input" });
    expect(H.kindRows()).toHaveLength(0);
    expect(dom.getElementById("prompts-kind-list").children[0]
      .hasClass("empty")).toBeTruthy();
    // Escape clears the box and the list again.
    filter.keydown("Escape");
    expect(filter.value).toBe("");
    expect(H.kindRows()).toHaveLength(5);
  });

  it("clicking a kind row selects it and rewrites the hash", async () => {
    await boot();
    rowFor("Loop iteration").click();
    expect(mod.state.selected).toBe("loop");
    expect(ctx.location.hash).toBe("#prompts/loop");
    expect(dom.getElementById("prompts-detail-title").textContent)
      .toBe("Loop iteration");
    // The selected row carries the selected class.
    expect(rowFor("Loop iteration").hasClass("selected")).toBeTruthy();
    expect(rowFor("Chat turn").hasClass("selected")).toBeFalsy();
    // The hash mirrors the selection in both directions: switching
    // back rewrites it to the newly selected kind.
    rowFor("Chat turn").click();
    expect(ctx.location.hash).toBe("#prompts/chat");
  });

  it("Enter and Space on a focused kind row select it", async () => {
    await boot();
    const loopRow = rowFor("Loop iteration");
    // The row is keyboard-focusable.
    expect(loopRow.getAttribute("tabindex")).toBe("0");
    loopRow.focus();
    loopRow.keydown("Enter");
    await settle();
    expect(mod.state.selected).toBe("loop");
    expect(ctx.location.hash).toBe("#prompts/loop");
    // Focus follows the re-rendered list onto the selected row.
    // (children is an HTMLCollection — no .find; iterate it instead.)
    const selectedRow = [...dom.getElementById("prompts-kind-list").children]
      .find((row) => row.hasClass("selected"));
    expect(selectedRow).toBeTruthy();
    expect(selectedRow.focused).toBeTruthy();
    // Space activates the focused row too (back to chat).
    const chatRow = rowFor("Chat turn");
    chatRow.focus();
    chatRow.keydown(" ");
    await settle();
    expect(mod.state.selected).toBe("chat");
    expect(ctx.location.hash).toBe("#prompts/chat");
  });

  it("a #prompts/<kind> deep link selects that kind on show", async () => {
    await boot({ hash: "#prompts/loop" });
    expect(mod.state.selected).toBe("loop");
    expect(dom.getElementById("prompts-detail-title").textContent)
      .toBe("Loop iteration");
    expect(rowFor("Loop iteration").hasClass("selected")).toBeTruthy();
  });

  it("Refresh refetches the catalog and keeps the selection", async () => {
    await boot();
    rowFor("Loop iteration").click();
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
