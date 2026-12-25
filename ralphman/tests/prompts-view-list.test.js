"use strict";

// Tests for the Prompts screen's left column (the kind list rows,
// which carry only the kind name) and the base-status chips in the
// detail header. Shared boot/fixtures live in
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

  // The header chip container next to the detail title.
  function headerChips() {
    return dom.getElementById("prompts-detail-chips");
  }

  // The base chip (a .prompts-chip that is not the stale chip) in the
  // header container.
  function baseChipOf(container) {
    return container.querySelectorAll(".prompts-chip")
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

  // Structural parity with the chats/logs selectors (the fake DOM
  // cannot assert pixels): the kind list is a bare ul.item-list that
  // sits directly in the panel — no .container-well wrapper — exactly
  // like #chat-list and #run-list. The wrapper is what previously made
  // it read as a different component (dark inset box, wrapping grid);
  // without it the shared .item-list li row chrome applies unmodified.
  it("is a bare item-list directly in the panel, like the chats list", async () => {
    await boot();
    const list = dom.getElementById("prompts-kind-list");
    expect(list.hasClass("item-list")).toBeTruthy();
    expect(list.tagName).toBe("UL");
    const panel = list.parentNode;
    expect(panel.hasClass("panel")).toBeTruthy();
    // No container well anywhere in the ancestry: a well would bring
    // the dark inset chrome and the wrapping-grid default back.
    for (let node = panel; node; node = node.parentNode) {
      if (node.hasClass) {
        expect(node.hasClass("container-well")).toBeFalsy();
      }
    }
  });

  it("chips configured bases amber in the header and rows carry none", async () => {
    await boot();
    // The first kind (Chat turn) is selected, so its amber chip renders
    // in the detail header.
    const chatChip = baseChipOf(headerChips());
    expect(chatChip.textContent).toBe("base: setting");
    expect(chatChip.hasClass("prompts-chip-custom")).toBeTruthy();
    // The kind rows show only the kind name: no chips anywhere in the
    // list.
    for (const row of H.kindRows()) {
      expect(row.querySelector(".prompts-chip")).toBe(null);
    }
    // Switching selection updates the header chips: Loop iteration is
    // also a configured setting (amber chip).
    rowFor("Loop iteration").querySelector("button.item-button").click();
    const loopChip = baseChipOf(headerChips());
    expect(loopChip.textContent).toBe("base: setting");
    expect(loopChip.hasClass("prompts-chip-custom")).toBeTruthy();
    // Kinds whose base is built entirely by their builder render no
    // base chip at all.
    for (const name of ["Subagent run", "Classifier / title"]) {
      rowFor(name).querySelector("button.item-button").click();
      expect(baseChipOf(headerChips())).toBe(null);
      expect(headerChips().querySelector(".prompts-chip")).toBe(null);
    }
  });

  it("a default-resolved base renders the neutral chip in the header", async () => {
    const h = H.setup([{ method: "GET", url: "/api/prompts",
      body: { kinds: { chat: { sections: [],
        base: { source: "default", configured: false,
          chars: 0, stale: false }, total_chars: 0, joined_chars: 0 } } } }]);
    // Rebind the helpers to this boot's DOM (the previous boot's
    // settle must not drain into the new boot's state).
    dom = h.dom; ctx = h.ctx; mod = h.mod; settle = h.settle;
    await settle();
    // Only the chat kind is in the catalog, so it is selected first.
    const chip = baseChipOf(headerChips());
    expect(chip.textContent).toBe("base: default");
    expect(chip.hasClass("prompts-chip-default")).toBeTruthy();
  });

  it("a known-stale configured base renders a distinct stale chip", async () => {
    const h = H.setup([{ method: "GET", url: "/api/prompts",
      body: { kinds: { loop: { sections: [],
        base: { source: "setting", configured: true, chars: 60,
          stale: true },
        total_chars: 0, joined_chars: 0 } } } }]);
    dom = h.dom; ctx = h.ctx; mod = h.mod; settle = h.settle;
    await settle();
    // Loop is the only kind in the catalog, so it is selected first.
    const chips = headerChips().querySelectorAll(".prompts-chip");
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
