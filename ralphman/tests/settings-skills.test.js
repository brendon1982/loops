"use strict";

// Tests for the settings view's skills surface: the skills folder
// input (the ``skillsDir`` key) and the per-consumer skill rows — two
// checkbox columns (Chat and Loop) seeded from the /api/skills
// listing's effective per-consumer state, saved as the per-consumer
// ``skills`` shape. Split out of settings-render.test.js (which keeps
// the form-structure and save-payload tests); shared boot/fixtures
// live in settings-test-helpers.js.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./settings-test-helpers.js");
const { setup, afterEachHook, SETTINGS, SKILL_ENTRIES } = helpers;

// The default routes with a skills listing whose entries carry the
// per-consumer effective flags: deploy-checklist on everywhere,
// goal-drafting off for the loop only (the loop default).
const SKILLS_ROUTES = [
  { method: "GET", url: "/api/settings",
    body: { settings: SETTINGS, defaults: SETTINGS } },
  { method: "GET", url: "/api/skills", body: { skills: SKILL_ENTRIES } },
  { method: "POST", url: "/api/settings",
    body: (u, o) => ({ ok: true, settings: JSON.parse((o && o.body) || "{}") }) },
];

describe("Settings view: skills folder + Chat/Loop checkbox columns", () => {
  let ctx, dom, el, mod, fetchMock;
  afterEach(afterEachHook);

  function setupWith(routes) {
    const handles = helpers.setup(routes || SKILLS_ROUTES);
    ctx = handles.ctx;
    dom = handles.dom;
    el = handles.el;
    mod = handles.mod;
    fetchMock = handles.fetchMock;
  }

  // The per-row Chat/Loop checkboxes in DOM order.
  function boxesOf(row) {
    return Array.from(row.querySelectorAll("input"));
  }

  // -- skills folder input ------------------------------------------------
  it("renders the skills folder input with its loaded value", async () => {
    setupWith();
    await mod.refresh();
    const field = dom.getElementById("setting-skills-dir");
    expect(field).toBeTruthy();
    // The loaded settings carry the default folder (.skills).
    expect(field.value).toBe(".skills");
    const withDir = Object.assign({}, SETTINGS, { skillsDir: "team-skills" });
    setupWith([
      { method: "GET", url: "/api/settings",
        body: { settings: withDir, defaults: withDir } },
    ]);
    await mod.refresh();
    expect(el.settingSkillsDir.value).toBe("team-skills");
  });

  it("the skills folder input carries a one-line hint", () => {
    setupWith();
    const section = Array.from(el.settingsForm.children).find(
      (c) => c.hasClass("settings-section")
        && c.find((node) => node.attributes.id === "setting-skills-dir"));
    const field = dom.getElementById("setting-skills-dir");
    const index = Array.from(section.children).indexOf(field);
    const hint = section.children[index + 1];
    expect(hint.hasClass("hint")).toBe(true);
    expect(hint.textContent).toContain(".skills");
    expect(hint.textContent).not.toContain("\n");
  });

  it("sends skillsDir in the save payload", async () => {
    setupWith();
    await mod.refresh();
    el.settingSkillsDir.value = "  team-skills  ";
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.skillsDir).toBe("team-skills");
  });

  // -- the two checkbox columns -------------------------------------------
  it("renders two checkbox columns (Chat and Loop) per skill row", async () => {
    setupWith();
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("deploy-checklist");
    expect(rows[0].textContent).toContain("workspace");
    expect(rows[1].textContent).toContain("goal-drafting");
    expect(rows[1].textContent).toContain("built-in");
    for (const row of rows) {
      const boxes = boxesOf(row);
      expect(boxes).toHaveLength(2);
      expect(boxes[0].parentNode.textContent).toContain("Chat");
      expect(boxes[1].parentNode.textContent).toContain("Loop");
    }
  });

  it("seeds each column from the per-consumer state, including the loop defaults", async () => {
    setupWith();
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    // deploy-checklist: on for chat and loop.
    const deploy = boxesOf(rows[0]);
    expect(deploy[0].checked).toBe(true);
    expect(deploy[1].checked).toBe(true);
    expect(rows[0].hasClass("disabled")).toBe(false);
    // goal-drafting: on for chat, OFF for loop (the loop default-off
    // board-orchestration skill, reflected in the seeded state).
    const draft = boxesOf(rows[1]);
    expect(draft[0].checked).toBe(true);
    expect(draft[1].checked).toBe(false);
    // A row is muted only when both consumers are off; goal-drafting
    // stays readable because chat still enables it.
    expect(rows[1].hasClass("disabled")).toBe(false);
  });

  it("seeds the columns from persisted per-consumer maps", async () => {
    // A listing whose effective flags are BOTH on, so an off checkbox
    // can only come from the persisted map (persisted wins over the
    // listing's effective defaults).
    const custom = Object.assign({}, SETTINGS, {
      skills: { chat: { "goal-drafting": false }, loop: {} },
    });
    const listing = SKILL_ENTRIES.map((e) => Object.assign({}, e,
      { enabled_chat: true, enabled_loop: true }));
    setupWith([
      { method: "GET", url: "/api/settings",
        body: { settings: custom, defaults: custom } },
      { method: "GET", url: "/api/skills", body: { skills: listing } },
      { method: "POST", url: "/api/settings",
        body: (u, o) => ({ ok: true, settings: JSON.parse((o && o.body) || "{}") }) },
    ]);
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    // The persisted chat off-flag wins over the listing's enabled_chat.
    const draft = boxesOf(rows[1]);
    expect(draft[0].checked).toBe(false);
    // The loop column has no persisted entry: the listing's effective
    // flag (on here) shows through.
    expect(draft[1].checked).toBe(true);
  });

  it("toggling one column updates only that consumer", async () => {
    setupWith();
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    const box = boxesOf(rows[0])[1]; // the Loop box for deploy-checklist
    box.checked = false;
    box.dispatchEvent({ type: "change" });
    // Chat stays on, so the row is not muted.
    expect(boxesOf(rows[0])[0].checked).toBe(true);
    expect(rows[0].hasClass("disabled")).toBe(false);
    // Uncheck chat too: now both columns are off and the row mutes.
    const chatBox = boxesOf(rows[0])[0];
    chatBox.checked = false;
    chatBox.dispatchEvent({ type: "change" });
    expect(rows[0].hasClass("disabled")).toBe(true);
  });

  // -- the save payload shape ---------------------------------------------
  it("saves the per-consumer shape with every row in both maps", async () => {
    setupWith();
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    // Turn goal-drafting off for chat (it ships off for the loop).
    const box = boxesOf(rows[1])[0];
    box.checked = false;
    box.dispatchEvent({ type: "change" });
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.skills).toEqual({
      chat: { "deploy-checklist": true, "goal-drafting": false },
      loop: { "deploy-checklist": true, "goal-drafting": false },
    });
  });

  it("keeps a disabled skill that is no longer resolvable across save", async () => {
    // An entry for a skill the listing no longer knows stays rendered
    // (disabled) and survives a save — in both columns.
    const custom = Object.assign({}, SETTINGS, {
      skills: {
        chat: { "renamed-away": false },
        loop: { "renamed-away": false },
      },
    });
    setupWith([
      { method: "GET", url: "/api/settings",
        body: { settings: custom, defaults: custom } },
      { method: "GET", url: "/api/skills",
        body: { skills: [{ name: "deploy-checklist",
          description: "", origin: "workspace",
          enabled_chat: true, enabled_loop: true }] } },
      { method: "POST", url: "/api/settings",
        body: (u, o) => ({ ok: true, settings: JSON.parse((o && o.body) || "{}") }) },
    ]);
    await mod.refresh();
    const rows = Array.from(el.settingSkills.children);
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("deploy-checklist");
    expect(rows[1].textContent).toContain("renamed-away");
    expect(rows[1].hasClass("disabled")).toBe(true);
    // Both seeded checkboxes are off; the save keeps the entry.
    for (const box of boxesOf(rows[1])) expect(box.checked).toBe(false);
    const ok = await mod.save();
    expect(ok).toBe(true);
    expect(fetchMock.lastBody.skills.chat["renamed-away"]).toBe(false);
    expect(fetchMock.lastBody.skills.loop["renamed-away"]).toBe(false);
  });

});

run();
