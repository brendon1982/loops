"use strict";

// Tests for the Prompts screen's right pane: the tab cluster and its
// four bodies (Structure, Current, Default, Diff). Shared
// boot/fixtures live in prompts-view-test-helpers.js.

const { describe, it, expect, run } = require("./harness.js");
const H = require("./prompts-view-test-helpers.js");

describe("Prompts screen: tabs", () => {
  let dom, ctx, mod, fetchCalls, settle;

  async function boot() {
    const h = H.setup(null);
    dom = h.dom; ctx = h.ctx; mod = h.mod; fetchCalls = h.fetchCalls;
    settle = h.settle;
    await settle();
  }

  const body = () => dom.getElementById("prompts-tab-body");

  // -- tab cluster ----------------------------------------------------------

  it("shows the four tabs with Structure active by default", async () => {
    await boot();
    expect(H.tabButtons().map((b) => b.textContent))
      .toEqual(["Structure", "Current", "Default", "Diff"]);
    expect(H.activeTab().textContent).toBe("Structure");
    // Every tab button carries the tab role, an id, and points at the
    // tabpanel body via aria-controls; the body carries the tabpanel
    // role.
    expect(H.tabButtons().every((b) => b.getAttribute("role") === "tab"))
      .toBeTruthy();
    expect(H.tabButtons().map((b) => b.getAttribute("id")))
      .toEqual(["prompts-tab-structure", "prompts-tab-current",
        "prompts-tab-default", "prompts-tab-diff"]);
    expect(H.tabButtons().every((b) =>
      b.getAttribute("aria-controls") === "prompts-tab-body"))
      .toBeTruthy();
    expect(body().getAttribute("role")).toBe("tabpanel");
  });

  it("clicking a tab swaps the active state and the body", async () => {
    await boot();
    H.tabButtons().find((b) => b.textContent === "Current").click();
    await settle();
    // renderDetail rebuilt the tab cluster: query the fresh buttons.
    const fresh = H.tabButtons();
    expect(H.activeTab().textContent).toBe("Current");
    const current = fresh.find((b) => b.textContent === "Current");
    expect(current.hasClass("active")).toBeTruthy();
    const structure = fresh.find((b) => b.textContent === "Structure");
    expect(structure.hasClass("active")).toBeFalsy();
    expect(structure.getAttribute("aria-selected")).toBe("false");
  });

  it("switching kind keeps the selected tab", async () => {
    await boot();
    H.tabButtons().find((b) => b.textContent === "Default").click();
    await settle();
    // Click the Loop iteration row's item button.
    const loopRow = H.kindRows().find((row) =>
      row.querySelector(".prompts-kind-name").textContent
        === "Loop iteration");
    loopRow.querySelector("button.item-button").click();
    await settle();
    expect(H.activeTab().textContent).toBe("Default");
    // The loop default render is shown.
    expect(body().querySelector(".prompts-message-text").textContent)
      .toBe(H.loopRender("default").messages[0].text);
  });

  // -- Current / Default bodies ----------------------------------------------

  it("Current renders the composed system prompt", async () => {
    await boot();
    H.tabButtons().find((b) => b.textContent === "Current").click();
    await settle();
    const messages = body().querySelectorAll(".prompts-message");
    expect(messages).toHaveLength(1);
    const head = messages[0].querySelector(".prompts-message-head");
    expect(head.textContent).toBe(
      "system_prompt  (" + H.chatRender("current").messages[0].text.length
      + " chars)");
    // The payload carries per-section metadata, so the message renders
    // as section blocks separated by dividers; concatenated they
    // reproduce the composed text exactly.
    const blocks = messages[0].querySelectorAll(".prompts-section-block");
    expect(blocks).toHaveLength(3);
    expect(blocks.map((block) => block.textContent).join("\n\n"))
      .toBe(H.chatRender("current").messages[0].text);
    expect(messages[0].querySelectorAll(".prompts-section-divider"))
      .toHaveLength(2);
    const calls = fetchCalls.calls
      .filter((c) => /^\/api\/prompts\/chat\?variant=current/.test(c.url));
    expect(calls.length > 0).toBeTruthy();
  });

  it("Default renders the default-variant text and caches per variant",
    async () => {
      await boot();
      H.tabButtons().find((b) => b.textContent === "Default").click();
      await settle();
      const blocks = body().querySelectorAll(".prompts-section-block");
      expect(blocks.map((block) => block.textContent).join("\n\n"))
        .toBe(H.chatRender("default").messages[0].text);
      const defaultCalls = fetchCalls.calls.filter((c) =>
        /^\/api\/prompts\/chat\?variant=default/.test(c.url));
      // Back and forth: the second Default visit is served from cache.
      H.tabButtons().find((b) => b.textContent === "Current").click();
      await settle();
      H.tabButtons().find((b) => b.textContent === "Default").click();
      await settle();
      expect(fetchCalls.calls.filter((c) =>
        /^\/api\/prompts\/chat\?variant=default/.test(c.url)))
        .toHaveLength(defaultCalls.length);
    });

  // -- Structure body ---------------------------------------------------------

  it("Structure shows one row per section with badge, condition, chars",
    async () => {
      await boot();
      const rows = body().querySelectorAll(".prompts-section-row");
      expect(rows).toHaveLength(3);
      // The head's name line carries the section name and char count;
      // the provenance badge and condition marker are separate spans
      // inside the head. Render-sourced sections carry no catalog-only
      // fields, so the char count reads from the section's full text.
      // The expand marker (▸/▾) prefix is not part of the label.
      const names = rows.map((row) => row
        .querySelector(".prompts-section-name").textContent);
      expect(names.map((t) => t.replace(/^[\u25b8\u25be] /, "")))
        .toEqual([
          "identity  (" + H.chatSectionTexts()[0].length + " chars)",
          "workspace  (" + H.chatSectionTexts()[1].length + " chars)",
          "tool_specs  (" + H.chatSectionTexts()[2].length + " chars)",
        ]);
      // Provenance badges: the settings key is kept; the identity
      // string maps to the short vocabulary, with the full provenance
      // string kept as the title.
      const badges = rows.map((row) =>
        row.querySelector(".prompts-provenance").textContent);
      expect(badges[1]).toBe("settings:chatSystemPrompt");
      expect(badges[0]).toBe("constant");
      expect(rows[0].querySelector(".prompts-provenance").getAttribute("title"))
        .toBe("ralphman.chat_engine.prompt_constants (mode variant)");
      expect(badges[2]).toBe("generated");
      // Condition markers come from the payload's included flag: the
      // workspace section (included: false) is unmet; the identity
      // row (included: true) is met even without a condition phrase.
      const workspaceBadge = rows[1].querySelector(".prompts-condition");
      expect(workspaceBadge.hasClass("prompts-condition-unmet")).toBeTruthy();
      expect(workspaceBadge.textContent)
        .toBe("conditional: when a workspace context is configured");
      const identityBadge = rows[0].querySelector(".prompts-condition");
      expect(identityBadge.hasClass("prompts-condition-met")).toBeTruthy();
      expect(identityBadge.textContent).toBe("included: always");
      const toolBadge = rows[2].querySelector(".prompts-condition");
      expect(toolBadge.hasClass("prompts-condition-met")).toBeTruthy();
      expect(toolBadge.textContent).toBe("included");
      // The head carries no prompt text: only the section name (+
      // char count), the provenance badge, and the condition marker.
      for (const row of rows) {
        const head = row.querySelector(".prompts-section-head");
        const name = head.querySelector(".prompts-section-name").textContent;
        expect(name.replace(/^[\u25b8\u25be] /, "")).toMatch(/^\w/);
        for (const section of H.chatSections()) {
          expect(name).not.toContain(section.preview);
        }
      }
      // The body carries the section text exactly once (the fixture
      // render carries preview-identical texts).
      expect(rows.map((row) =>
        row.querySelector(".prompts-section-body").textContent))
        .toEqual(H.chatSectionTexts());
    });

  it("a long unrecognized provenance renders its full label, no truncation",
    async () => {
      // An unrecognized provenance string (no vocabulary match) used
      // to render truncated with a "..." suffix; the badge now
      // carries the full raw string (it wraps inside its pill), and
      // the title keeps the full string as before.
      const longProvenance = "drafted by the team during the "
        + "quarterly offsite retreat";
      expect(longProvenance.length > 24).toBeTruthy();
      const routes = H.defaultRoutes();
      const sections = H.chatSections();
      sections[2] = Object.assign({}, sections[2],
        { provenance: longProvenance });
      const catalog = H.catalogFixture();
      catalog.kinds.chat.sections = sections;
      // The Structure tab renders the catalog's sections, but the
      // chat render payload also carries per-section metadata; both
      // routes get the overridden provenance so the fixtures stay
      // consistent.
      // Replace the fixture's chat render routes (identity match on
      // the route objects) with copies carrying the overridden
      // provenance; everything else (the catalog, the loop routes)
      // stays as-is.
      const chatRoutes = routes.map((route) => {
        if (route.url === "/api/prompts") {
          return Object.assign({}, route, { body: catalog });
        }
        // Match the chat render routes on the stable fragments of
        // their URL (plain substring checks — no regex escaping).
        const urlText = route.url instanceof RegExp
          ? route.url.source : route.url;
        if (!urlText.includes("prompts") || !urlText.includes("chat")
            || !urlText.includes("variant=")) {
          return route;
        }
        if (!urlText.includes("/api")) {
          return route;
        }
        const variant = urlText.includes("variant=current")
          ? "current" : "default";
        const render = H.chatRender(variant);
        render.messages[0].sections[2].provenance = longProvenance;
        render.messages[0].text = render.messages[0].sections
          .map((s) => s.text).join("\n\n");
        return { method: "GET", url: route.url, body: render };
      });
      const h = H.setup(chatRoutes);
      await h.settle();
      const rows = h.dom.getElementById("prompts-tab-body")
        .querySelectorAll(".prompts-section-row");
      const badge = rows[2].querySelector(".prompts-provenance");
      expect(badge.textContent).toBe(longProvenance);
      expect(badge.getAttribute("title")).toBe(longProvenance);
      expect(badge.textContent).not.toContain("...");
    });

  it("the first section starts expanded; the second lazy-loads on expand",
    async () => {
      await boot();
      const rows = body().querySelectorAll(".prompts-section-row");
      // First row: starts expanded with the ▾ marker, and its lazy
      // body load has already landed the full section text.
      const firstBody = rows[0].querySelector(".prompts-section-body");
      expect(firstBody.hidden).toBeFalsy();
      expect(firstBody.textContent).toBe(H.chatSectionTexts()[0]);
      // The collapsible head keeps aria-expanded in sync.
      expect(rows[0].querySelector(".prompts-section-head")
        .getAttribute("aria-expanded")).toBe("true");
      expect(rows[0].querySelector(".prompts-section-name").textContent)
        .toMatch(/^▾/);
      // Collapsing and reopening the first row keeps the loaded text.
      const firstHead = rows[0].querySelector(".prompts-section-head");
      firstHead.click();
      await settle();
      expect(firstBody.hidden).toBeTruthy();
      expect(firstHead.getAttribute("aria-expanded")).toBe("false");
      firstHead.click();
      await settle();
      expect(firstBody.hidden).toBeFalsy();
      expect(firstHead.getAttribute("aria-expanded")).toBe("true");
      expect(firstBody.textContent).toBe(H.chatSectionTexts()[0]);
      expect(rows[0].querySelector(".prompts-section-name").textContent)
        .toMatch(/^▾/);
      // Second row: collapsed, and a collapsed row shows zero prompt
      // text outside the body — the head carries no preview line.
      const secondBody = rows[1].querySelector(".prompts-section-body");
      expect(secondBody.hidden).toBeTruthy();
      const secondHeadText = rows[1]
        .querySelector(".prompts-section-head").textContent;
      expect(secondHeadText).not.toContain(
        H.chatSections()[1].preview);
      expect(rows[1].querySelector(".prompts-section-name").textContent)
        .toMatch(/^▸/);
      // Expanding the second row lazy-fetches the current render (if
      // not already cached) and fills the full section text.
      const before = fetchCalls.calls.length;
      rows[1].querySelector(".prompts-section-head").click();
      await settle();
      expect(secondBody.hidden).toBeFalsy();
      expect(secondBody.textContent).toBe(H.chatSectionTexts()[1]);
      expect(fetchCalls.calls.length - before <= 1).toBeTruthy();
    });

  it("collapsing and reopening a section keeps the loaded body",
    async () => {
      await boot();
      const rows = body().querySelectorAll(".prompts-section-row");
      const head = rows[1].querySelector(".prompts-section-head");
      head.click();
      await settle();
      const bodyEl = rows[1].querySelector(".prompts-section-body");
      const loaded = bodyEl.textContent;
      expect(loaded).toBe(H.chatSectionTexts()[1]);
      head.click(); // collapse
      await settle();
      expect(bodyEl.hidden).toBeTruthy();
      head.click(); // reopen: no reload, body kept
      await settle();
      expect(bodyEl.hidden).toBeFalsy();
      expect(bodyEl.textContent).toBe(loaded);
    });

});

run();
