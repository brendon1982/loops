"use strict";

// Tests for the toolPolicy settings-block surface of the settings
// view: the flat "Tool policy" fields render from and save back to
// the nested block (empty field = null = the flat-key fallback the
// server's chain reads), the client validation mirrors the server's
// _clean_tool_policy rules, and the superseded flat fields' hints
// name their policy-block equivalent. Boot/fixtures live in
// settings-test-helpers.js (same seam as the other settings split
// modules).

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS } = helpers;

describe("Settings view: tool policy block", () => {
  let ctx, dom, el, mod, fetchMock, toastCards, toastTexts;
  afterEach(afterEachHook);

  function setupRoutes(routes) {
    const handles = helpers.setup(routes);
    ctx = handles.ctx;
    dom = handles.dom;
    el = handles.el;
    mod = handles.mod;
    fetchMock = handles.fetchMock;
    toastCards = handles.toastCards;
    toastTexts = handles.toastTexts;
  }

  const DEFAULT_ROUTES = [
    { method: "GET", url: "/api/settings",
      body: { settings: SETTINGS, defaults: SETTINGS } },
    { method: "POST", url: "/api/settings",
      body: (url, options) => ({ ok: true,
        settings: JSON.parse((options && options.body) || "{}") }) },
  ];

  // The fields the toolPolicy block renders into (el key -> nested
  // block path, for the shape assertions).
  const POLICY_FIELDS = [
    ["settingToolPolicyCeilingChars", "resultCeilingChars"],
    ["settingToolPolicyCeilingRunCommand", "runCommandChars"],
    ["settingToolPolicyProgressReadChars", "progressReadChars"],
  ];

  // -- render ------------------------------------------------------------
  it("renders the default toolPolicy block into the flat fields", async () => {
    setupRoutes();
    await mod.refresh();
    expect(el.settingToolPolicyCeilingChars.value).toBe("32000");
    // The default override map is empty: the flat keys are the
    // fallback ceilings, so the per-tool field renders empty.
    expect(el.settingToolPolicyCeilingRunCommand.value).toBe("");
    expect(el.settingToolPolicyProgressReadChars.value).toBe("102400");
  });

  it("renders a configured toolPolicy block into the flat fields", async () => {
    const configured = Object.assign({}, SETTINGS, {
      toolPolicy: {
        resultCeiling: {
          chars: 50000,
          tools: { run_command: 200000 },
        },
        progressRead: { chars: 90000 },
      },
    });
    setupRoutes([
      { method: "GET", url: "/api/settings",
        body: { settings: configured, defaults: SETTINGS } },
    ]);
    await mod.refresh();
    expect(el.settingToolPolicyCeilingChars.value).toBe("50000");
    expect(el.settingToolPolicyCeilingRunCommand.value).toBe("200000");
    expect(el.settingToolPolicyProgressReadChars.value).toBe("90000");
  });

  it("renders null and a missing block as empty fields", async () => {
    for (const block of [
      null,
      {},
      { resultCeiling: { chars: null, tools: { run_command: null } },
        progressRead: { chars: null } },
    ]) {
      const custom = Object.assign({}, SETTINGS, { toolPolicy: block });
      setupRoutes([
        { method: "GET", url: "/api/settings",
          body: { settings: custom, defaults: SETTINGS } },
      ]);
      await mod.refresh();
      for (const [key] of POLICY_FIELDS) {
        expect(el[key].value).toBe("");
      }
    }
  });

  it("the reset button restores the default toolPolicy fields", async () => {
    const configured = Object.assign({}, SETTINGS, {
      toolPolicy: {
        resultCeiling: { chars: 50000, tools: { run_command: 200000 } },
        progressRead: { chars: 90000 },
      },
    });
    setupRoutes([
      { method: "GET", url: "/api/settings",
        body: { settings: configured, defaults: SETTINGS } },
    ]);
    await mod.refresh();
    el.btnResetSettings.click();
    await flush();
    expect(el.settingToolPolicyCeilingChars.value).toBe("32000");
    expect(el.settingToolPolicyCeilingRunCommand.value).toBe("");
    expect(el.settingToolPolicyProgressReadChars.value).toBe("102400");
  });

  // -- save round-trip ---------------------------------------------------
  it("sends the default toolPolicy block in the save payload", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.toolPolicy).toEqual({
      resultCeiling: {
        chars: 32000,
        // The block keeps its tools.compact key (output truncation
        // only); no UI field feeds it, so the save side always sends
        // an explicit null for it.
        tools: { run_command: null, compact: null },
      },
      progressRead: { chars: 102400 },
    });
  });

  it("an empty per-tool field saves an explicit null override", async () => {
    const configured = Object.assign({}, SETTINGS, {
      toolPolicy: {
        resultCeiling: { chars: 50000, tools: { run_command: 200000 } },
        progressRead: { chars: 90000 },
      },
    });
    setupRoutes([
      { method: "GET", url: "/api/settings",
        body: { settings: configured, defaults: SETTINGS } },
      { method: "POST", url: "/api/settings",
        body: (url, options) => ({ ok: true,
          settings: JSON.parse((options && options.body) || "{}") }) },
    ]);
    await mod.refresh();
    // Clearing the run_command override falls back to the flat key:
    // the saved shape is an explicit null, not a missing entry.
    el.settingToolPolicyCeilingRunCommand.value = "";
    el.settingToolPolicyCeilingRunCommand.control
      .dispatchEvent({ type: "input" });
    const ok = await mod.save();
    expect(ok).toBe(true);
    const tools = fetchMock.lastBody.toolPolicy.resultCeiling.tools;
    expect(tools.run_command).toBeNull();
    // The other overrides round-trip untouched.
    expect(fetchMock.lastBody.toolPolicy.resultCeiling.chars).toBe(50000);
    expect(fetchMock.lastBody.toolPolicy.progressRead.chars).toBe(90000);
  });

  it("edits to the toolPolicy fields flow into the save payload", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyCeilingChars.value = "40000";
    el.settingToolPolicyCeilingChars.control
      .dispatchEvent({ type: "input" });
    el.settingToolPolicyCeilingRunCommand.value = "200000";
    el.settingToolPolicyCeilingRunCommand.control
      .dispatchEvent({ type: "input" });
    el.settingToolPolicyProgressReadChars.value = "90000";
    el.settingToolPolicyProgressReadChars.control
      .dispatchEvent({ type: "input" });
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.toolPolicy).toEqual({
      resultCeiling: {
        chars: 40000,
        tools: { run_command: 200000, compact: null },
      },
      progressRead: { chars: 90000 },
    });
  });

  // -- validation --------------------------------------------------------
  it("rejects a cross-tool ceiling below 1000 without calling the API",
     async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyCeilingChars.value = "999";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent)
      .toContain("toolPolicy.resultCeiling.chars must be at least 1000.");
    expect(toastTexts()[0])
      .toContain("toolPolicy.resultCeiling.chars must be at least 1000.");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects a per-tool override below 1000", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyCeilingRunCommand.value = "500";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent)
      .toContain("toolPolicy.resultCeiling.tools entries must be at "
        + "least 1000.");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects a non-integer per-tool override", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyCeilingRunCommand.value = "abc";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent)
      .toContain("toolPolicy.resultCeiling.tools entries must be at "
        + "least 1000.");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("rejects a progress read ceiling below 1000", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyProgressReadChars.value = "999";
    const ok = await mod.save();
    expect(ok).toBe(false);
    expect(el.settingsMessage.textContent)
      .toContain("toolPolicy.progressRead.chars must be at least 1000.");
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  });

  it("accepts a toolPolicy ceiling of exactly 1000", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyCeilingChars.value = "1000";
    el.settingToolPolicyCeilingRunCommand.value = "1000";
    el.settingToolPolicyProgressReadChars.value = "1000";
    const ok = await mod.save();
    expect(ok).toBe(true);
    const block = fetchMock.lastBody.toolPolicy;
    expect(block.resultCeiling.chars).toBe(1000);
    expect(block.resultCeiling.tools.run_command).toBe(1000);
    expect(block.progressRead.chars).toBe(1000);
  });

  it("accepts empty (null) toolPolicy fields", async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    el.settingToolPolicyCeilingChars.value = "";
    el.settingToolPolicyProgressReadChars.value = "";
    const ok = await mod.save();
    expect(ok).toBe(true);
    const block = fetchMock.lastBody.toolPolicy;
    expect(block.resultCeiling.chars).toBeNull();
    expect(block.progressRead.chars).toBeNull();
  });

  it("a valid save leaves the toolPolicy fields in no error state",
     async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    // Fail once on a policy field, then fix it and save for real: the
    // block's keys map to no single field, so no field is ever marked
    // — only the status line and toast carry the failure.
    el.settingToolPolicyCeilingChars.value = "999";
    expect(await mod.save()).toBe(false);
    for (const [key] of POLICY_FIELDS) {
      expect(el[key].hasClass("invalid")).toBeFalsy();
      expect(el[key].error).toBe("");
    }
    el.settingToolPolicyCeilingChars.value = "40000";
    expect(await mod.save()).toBe(true);
    for (const [key] of POLICY_FIELDS) {
      expect(el[key].hasClass("invalid")).toBeFalsy();
    }
  });

  // -- markers -----------------------------------------------------------
  it("the toolPolicy fields take their baselines from the defaults",
     async () => {
    setupRoutes(DEFAULT_ROUTES);
    await mod.refresh();
    // Untouched fields never show the marker even when the value
    // drifts; a touched edit does.
    el.settingToolPolicyCeilingChars.value = "40000";
    expect(el.settingToolPolicyCeilingChars.hasClass("modified"))
      .toBe(false);
    el.settingToolPolicyCeilingChars.control
      .dispatchEvent({ type: "input" });
    expect(el.settingToolPolicyCeilingChars.hasClass("modified"))
      .toBe(true);
    // An empty field (null baseline) marked, then unmarked on revert.
    el.settingToolPolicyCeilingRunCommand.value = "200000";
    el.settingToolPolicyCeilingRunCommand.control
      .dispatchEvent({ type: "input" });
    expect(el.settingToolPolicyCeilingRunCommand.hasClass("modified"))
      .toBe(true);
    el.settingToolPolicyCeilingRunCommand.value = "";
    el.settingToolPolicyCeilingRunCommand.control
      .dispatchEvent({ type: "input" });
    expect(el.settingToolPolicyCeilingRunCommand.hasClass("modified"))
      .toBe(false);
  });

  // -- superseded flat-key hints ------------------------------------------
  // (The compact summary cap's hint names the block only to say its
  // tools.compact key is output truncation — the flat setting is the
  // input cap's single source — so it is asserted separately below.)
  it("the superseded flat fields' hints name the policy equivalent",
     async () => {
    setupRoutes();
    await mod.refresh();
    for (const id of ["setting-board-tool-max-chars", "setting-max-output"]) {
      const hint = (dom.getElementById(id).getAttribute("hint") || "")
        .toLowerCase();
      expect(hint).toContain("tool policy");
      expect(hint).toContain("tool policy section");
    }
  });

  it("the compact summary field's hint marks the flat cap as the input source",
     async () => {
    setupRoutes();
    await mod.refresh();
    const hint = (dom.getElementById("setting-compact-summary-max-chars")
      .getAttribute("hint") || "").toLowerCase();
    expect(hint).toContain("input validation");
    expect(hint).toContain("rendered result text only");
  });

});

run();
