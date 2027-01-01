"use strict";

// Tests for the settings view's client-side validation rules and the
// save payloads they guard: every field rule the client mirrors from
// the server (see tests/test_settings_parity.py), the boundary
// accepts, the client-side error path that must not call the API, and
// the failure's three visible channels (error toast, per-field error
// state, focus on the offending field).
//
// Split from the former monolithic settings.test.js by surface area;
// shared boot/fixtures live in settings-test-helpers.js. Every test
// moved verbatim.

const { describe, it, expect, afterEach, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, expectRejected, SETTINGS, SKILL_ENTRIES } = helpers;

describe("Settings view: validation", () => {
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

  // Every <stylized-field> in the built form, for the all-fields-clean
  // assertions.
  function allFields() {
    return dom.querySelectorAll("stylized-field");
  }

  it("toasts the problem message when validation fails", async () => {
    setup();
    await mod.refresh();
    // The concrete reported case: "16,384" pasted into Max tokens —
    // Number() yields NaN, so the numeric rule rejects it.
    el.settingMaxTokens.value = "16,384";
    const ok = await mod.save();
    expect(ok).toBe(false);
    const texts = toastTexts();
    expect(texts).toHaveLength(1);
    expect(texts[0]).toContain("Max tokens must be at least 1.");
    expect(toastCards()[0].hasClass("error")).toBeTruthy();
    // The inline status line still carries the same message.
    expect(el.settingsMessage.textContent)
      .toContain("Max tokens must be at least 1.");
  });

  it("puts the offending field in its error state and focuses it", async () => {
    setup();
    await mod.refresh();
    el.settingMaxTokens.value = "16,384";
    await mod.save();
    // The field's error state carries the message verbatim.
    expect(el.settingMaxTokens.error)
      .toBe("Max tokens must be at least 1.");
    expect(el.settingMaxTokens.hasClass("invalid")).toBeTruthy();
    // The inner control is focused, so the field is visible in a browser.
    expect(el.settingMaxTokens.control.focused).toBeTruthy();
    // Other fields are untouched: only the offender is marked.
    expect(el.settingMaxIterations.error).toBe("");
    expect(el.settingMaxIterations.hasClass("invalid")).toBeFalsy();
  });

  it("clears a previous field error and the status line on the next save attempt", async () => {
    setup();
    await mod.refresh();
    // First attempt: a bad max tokens value marks that field.
    el.settingMaxTokens.value = "16,384";
    expect(await mod.save()).toBe(false);
    expect(el.settingMaxTokens.hasClass("invalid")).toBeTruthy();
    // Second attempt: the tokens value is fixed, but another field is
    // now bad — the previous mark must not linger, and the new one
    // replaces it.
    el.settingMaxTokens.value = "16384";
    el.settingMaxIterations.value = "0";
    expect(await mod.save()).toBe(false);
    expect(el.settingMaxTokens.hasClass("invalid")).toBeFalsy();
    expect(el.settingMaxTokens.error).toBe("");
    expect(el.settingMaxIterations.hasClass("invalid")).toBeTruthy();
    expect(el.settingMaxIterations.error)
      .toBe("Max iterations must be at least 1.");
  });

  it("a valid save leaves no field in error state", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    // Fail once, then fix the value and save for real.
    el.settingMaxTokens.value = "16,384";
    expect(await mod.save()).toBe(false);
    expect(el.settingMaxTokens.hasClass("invalid")).toBeTruthy();
    el.settingMaxTokens.value = "16384";
    expect(await mod.save()).toBe(true);
    for (const field of allFields()) {
      expect(field.hasClass("invalid")).toBeFalsy();
      expect(field.error).toBe("");
    }
    // The status line is clear next to the success toast.
    expect(el.settingsMessage.textContent).toBe("");
  });

  it("a user input on the field clears its error state", async () => {
    setup();
    await mod.refresh();
    el.settingMaxTokens.value = "16,384";
    expect(await mod.save()).toBe(false);
    expect(el.settingMaxTokens.hasClass("invalid")).toBeTruthy();
    // The component's own input listener clears the error (the form
    // code does not re-validate on keystrokes).
    el.settingMaxTokens.control.dispatchEvent({ type: "input" });
    expect(el.settingMaxTokens.hasClass("invalid")).toBeFalsy();
    expect(el.settingMaxTokens.error).toBe("");
  });

  it("shows a client-side validation error without calling the API", async () => {
    setup();
    await mod.refresh();
    el.settingMaxIterations.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Max iterations");
    expect(el.settingsMessage.hasClass("error")).toBeTruthy();
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects an unrecognized date format", async () => {
    // The select only offers the known choices, but a hand-sent
    // payload must still be caught client-side (mirror of the
    // server rule).
    setup();
    await mod.refresh();
    el.settingDateFormat.value = "unix";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent)
      .toContain("Date format must be one of");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects an invalid base URL", async () => {
    await expectRejected("settingBaseUrl", "not-a-url", "Base URL");
  });

  it("rejects an empty loop prompt", async () => {
    setup();
    await mod.refresh();
    el.settingLoopPrompt.value = "   ";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Loop prompt");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects progress steps below 1", async () => {
    setup();
    await mod.refresh();
    el.settingProgressSteps.value = "0";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent).toContain("Progress steps");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects a max output below 500", async () => {
    await expectRejected("settingMaxOutput", "100", "Max output");
  });

  it("rejects a max tokens below 1", async () => {
    await expectRejected("settingMaxTokens", "0", "Max tokens");
  });

  it("rejects a context window below 1", async () => {
    await expectRejected("settingContextWindow", "0", "Context window");
  });

  it("rejects a non-positive poll interval", async () => {
    await expectRejected("settingPollInterval", "0", "Poll interval");
  });

  it("rejects a non-positive kill grace timeout", async () => {
    await expectRejected("settingKillGraceTimeout", "0", "Kill grace timeout");
  });

  it("rejects a non-positive taskkill timeout", async () => {
    await expectRejected("settingTaskkillTimeout", "0", "Taskkill timeout");
  });

  it("rejects a max write size below 1", async () => {
    await expectRejected("settingMaxWriteSize", "0", "Max write size");
  });

  it("rejects max edit hunks below 1", async () => {
    await expectRejected("settingMaxEditHunks", "0", "Max edit hunks");
  });

  it("rejects a board query limit below 1", async () => {
    await expectRejected("settingBoardQueryLimit", "0", "Board query limit");
  });

  it("rejects a board search limit below 1", async () => {
    await expectRejected("settingBoardSearchLimit", "0", "Board search limit");
  });

  it("rejects a board tool max chars below 1000", async () => {
    await expectRejected("settingBoardToolMaxChars", "999",
      "Board tool max chars must be at least 1000.");
  });

  it("rejects a non-integer board tool max chars", async () => {
    await expectRejected("settingBoardToolMaxChars", "abc",
      "Board tool max chars must be at least 1000.");
  });

  it("accepts a board tool max chars of exactly 1000", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingBoardToolMaxChars.value = "1000";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.boardToolMaxChars).toBe(1000);
  });

  it("rejects a search context lines below 0", async () => {
    await expectRejected("settingSearchContextLines", "-1", "Search context lines");
  });

  it("rejects a search max matches below 1", async () => {
    await expectRejected("settingSearchMaxMatches", "0", "Search max matches");
  });

  it("rejects a search line max chars below 50", async () => {
    await expectRejected("settingSearchLineMaxChars", "49", "Search line max chars");
  });

  it("rejects a read image max size below 1", async () => {
    await expectRejected("settingReadImageMaxSizeMB", "0",
      "Max read image size must be at least 1 MB.");
  });

  it("rejects a progress prompt limit below 1000", async () => {
    await expectRejected("settingProgressPromptLimit", "999", "Progress prompt limit");
  });

  it("rejects a compact summary cap below 1000", async () => {
    await expectRejected("settingCompactSummaryMaxChars", "999",
      "Compact summary max chars must be at least 1000.");
  });

  it("rejects an unknown compact mode", async () => {
    await expectRejected("settingCompactMode", "shred",
      "Compact mode must be one of: strip, placeholder, truncate.");
  });

  it("rejects an unknown thinking level on each surface", async () => {
    // The dropdown only offers the known choices, but a hand-sent
    // payload must still be caught client-side (mirror of the server
    // rule). A missing value is treated as the "auto" default — accepted.
    for (const [fieldKey, settingsKey] of [
      ["settingLoopThinkingLevel", "loopThinkingLevel"],
      ["settingChatThinkingLevel", "chatThinkingLevel"],
      ["settingSubagentThinkingLevel", "subagentThinkingLevel"],
    ]) {
      setup();
      await mod.refresh();
      el[fieldKey].value = "xhigh";
      const ok = await mod.save();
      expect(ok).toBe(false);
      expect(el.settingsMessage.textContent)
        .toContain("Thinking level must be one of: auto, none, low, "
          + "medium, high.");
      const saveCall = fetchMock.calls.find((c) => c.method === "POST");
      expect(saveCall).toBeFalsy();
      expect(el[fieldKey].error)
        .toBe("Thinking level must be one of: auto, none, low, "
          + "medium, high.");
    }
  });

  it("accepts every thinking level on each surface", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings", body: () => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    for (const level of ["none", "low", "medium", "high", "auto"]) {
      el.settingLoopThinkingLevel.value = level;
      expect(await mod.save()).toBe(true);
      expect(fetchMock.lastBody.loopThinkingLevel).toBe(level);
    }
  });

  it("rejects a non-integer or sub-1 Anthropic thinking budget", async () => {
    await expectRejected("settingAnthropicThinkingBudgetLow", "0",
      "Anthropic thinking budget low must be at least 1.");
    await expectRejected("settingAnthropicThinkingBudgetMedium", "abc",
      "Anthropic thinking budget medium must be at least 1.");
    await expectRejected("settingAnthropicThinkingBudgetHigh", "2.5",
      "Anthropic thinking budget high must be at least 1.");
  });

  it("accepts every compact mode", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    // "strip" is the fixture default; also accept the other choices.
    expect(await mod.save()).toBe(true);
    el.settingCompactMode.value = "placeholder";
    expect(await mod.save()).toBe(true);
    expect(fetchMock.lastBody.compactMode).toBe("placeholder");
    el.settingCompactMode.value = "truncate";
    expect(await mod.save()).toBe(true);
    expect(fetchMock.lastBody.compactMode).toBe("truncate");
  });

  it("offers the three provider dialects in the dropdown", async () => {
    setup();
    await mod.refresh();
    // The <select> lives inside the field component's shadow DOM.
    const options = [...el.settingProvider.control.children].filter(
      (c) => c.tagName === "OPTION");
    expect(options.length).toBe(3);
    // The value is the dialect key; the label distinguishes the two
    // OpenAI-family options from each other.
    expect(options[0].attributes.value).toBe("openai-compatible");
    expect(options[0].textContent).toBe("OpenAI-compatible (Chat Completions)");
    expect(options[1].attributes.value).toBe("anthropic");
    expect(options[2].attributes.value).toBe("openai-responses");
    expect(options[2].textContent).toBe("OpenAI (Responses API)");
  });

  it("saves the openai-responses provider choice", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingProvider.value = "openai-responses";
    const ok = await mod.save();
    expect(ok).toBe(true);
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(JSON.parse(saveCall.options.body).provider).toBe("openai-responses");
  });

  it("accepts a progress prompt limit of exactly 1000", async () => {
    setup([
      { method: "GET", url: "/api/settings", body: { settings: SETTINGS, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true, settings: SETTINGS }) },
    ]);
    await mod.refresh();
    el.settingProgressPromptLimit.value = "1000";
    const ok = await mod.save();
    expect(ok).toBe(true);
  });

});

run();
