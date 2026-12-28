"use strict";

// Tests for the settings view's thinking-level and Anthropic thinking
// budget rendering: the level dropdowns' option lists, population from
// GET /api/settings (including the "auto" fallback for settings files
// that predate the keys), the save-payload shape, and the budget
// number fields' population/save round-trip. Split from
// settings-render.test.js by surface area (thinking settings); shared
// boot/fixtures live in settings-test-helpers.js. Every test moved
// verbatim.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS } = helpers;

describe("Settings view: thinking settings rendering", () => {
  // Per-boot handles; the local setup() wrapper captures them so the
  // test bodies keep the exact names from the monolith.
  let ctx, dom, el, mod, fetchMock, toastCards, toastTexts;
  afterEach(afterEachHook);

  function setup(routes) {
    const handles = helpers.setup(routes);
    ctx = handles.ctx;
    dom = handles.dom;
    el = handles.el;
    mod = handles.mod;
    fetchMock = handles.fetchMock;
    toastCards = handles.toastCards;
    toastTexts = handles.toastTexts;
  }

  it("offers the thinking-level choices in each dropdown, auto first", async () => {
    // The options live in the field's shadow DOM; the el handles only
    // resolve after a boot + refresh (the peers are async for the same
    // reason). The refresh does not touch the option list.
    setup();
    await mod.refresh();
    // The three thinking-level dropdowns (loop/chat/subagent) each
    // offer the settled option list; "" (unset) and "auto" share the
    // "Auto (default)" label, then none/low/medium/high.
    for (const field of [el.settingLoopThinkingLevel,
                         el.settingChatThinkingLevel,
                         el.settingSubagentThinkingLevel]) {
      const options = Array.from(field.control.children);
      expect(options).toHaveLength(6);
      expect(options[0].attributes.value).toBe("");
      expect(options[0].textContent).toBe("Auto (default)");
      expect(options[1].attributes.value).toBe("auto");
      expect(options[1].textContent).toBe("Auto (default)");
      expect(options[2].attributes.value).toBe("none");
      expect(options[3].attributes.value).toBe("low");
      expect(options[4].attributes.value).toBe("medium");
      expect(options[5].attributes.value).toBe("high");
    }
  });

  it("populates the thinking-level dropdowns from GET /api/settings", async () => {
    const custom = Object.assign({}, SETTINGS, {
      loopThinkingLevel: "high",
      chatThinkingLevel: "none",
      subagentThinkingLevel: "low",
    });
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: custom, defaults: custom } },
    ]);
    await mod.refresh();
    expect(el.settingLoopThinkingLevel.value).toBe("high");
    expect(el.settingChatThinkingLevel.value).toBe("none");
    expect(el.settingSubagentThinkingLevel.value).toBe("low");
  });

  it("missing thinking levels fall back to auto on load", async () => {
    // Settings written before the thinking keys existed must not blank
    // the dropdowns: render defaults each missing level to "auto".
    const legacy = Object.assign({}, SETTINGS);
    delete legacy.loopThinkingLevel;
    delete legacy.chatThinkingLevel;
    delete legacy.subagentThinkingLevel;
    setup([
      { method: "GET", url: "/api/settings",
        body: { settings: legacy, defaults: SETTINGS } },
    ]);
    await mod.refresh();
    expect(el.settingLoopThinkingLevel.value).toBe("auto");
    expect(el.settingChatThinkingLevel.value).toBe("auto");
    expect(el.settingSubagentThinkingLevel.value).toBe("auto");
  });

  it("sends the thinking levels in the save payload", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    expect(el.settingLoopThinkingLevel.value).toBe("auto");
    el.settingLoopThinkingLevel.value = "high";
    el.settingChatThinkingLevel.value = "none";
    el.settingSubagentThinkingLevel.value = "low";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.loopThinkingLevel).toBe("high");
    expect(fetchMock.lastBody.chatThinkingLevel).toBe("none");
    expect(fetchMock.lastBody.subagentThinkingLevel).toBe("low");
    // The "" (unset) option stores as "auto": the server's
    // THINKING_LEVELS has no "" member.
    el.settingLoopThinkingLevel.value = "";
    const ok2 = await mod.save();
    expect(ok2).toBe(true);
    expect(fetchMock.lastBody.loopThinkingLevel).toBe("auto");
  });

  it("populates the Anthropic thinking budgets and sends them on save", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    expect(el.settingAnthropicThinkingBudgetLow.value).toBe("2048");
    expect(el.settingAnthropicThinkingBudgetMedium.value).toBe("8192");
    expect(el.settingAnthropicThinkingBudgetHigh.value).toBe("16384");
    el.settingAnthropicThinkingBudgetLow.value = "1024";
    el.settingAnthropicThinkingBudgetMedium.value = "4096";
    el.settingAnthropicThinkingBudgetHigh.value = "32768";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.anthropicThinkingBudgetLow).toBe(1024);
    expect(fetchMock.lastBody.anthropicThinkingBudgetMedium).toBe(4096);
    expect(fetchMock.lastBody.anthropicThinkingBudgetHigh).toBe(32768);
  });


});

run();
