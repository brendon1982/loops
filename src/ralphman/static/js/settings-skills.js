"use strict";

// Settings view: the skills section — the skills folder field
// (the ``skillsDir`` key) and the per-consumer skill rows. One row per
// skill with an enable checkbox PER CONSUMER — Chat, Loop, and
// Subagent — backed by the ``skills.chat`` / ``skills.loop`` /
// ``skills.subagent`` settings maps. Extracted from settings.js (kept
// together: the row rendering, the per-consumer map state and the
// row<->map sync are one cohesive unit). Loaded before settings.js;
// ``createSkillsSection`` returns the factory the settings module wires
// into its render/collect flow.

function createSkillsSection(deps) {
  const { el } = deps;

  const CONSUMERS = ["chat", "loop", "subagent"];

  // The per-consumer skill enable maps (the ``skills`` settings key):
  // ``{ chat: {name: bool}, loop: {name: bool}, subagent: {name: bool} }``.
  // Seeded from the
  // loaded settings and updated from the row checkboxes. Entries
  // whose name is not currently resolvable (e.g. a disabled built-in
  // renamed in a future release) stay in these maps so a save
  // round-trip never drops them.
  const state = { skills: { chat: {}, loop: {}, subagent: {} } };

  // Copy the per-consumer maps out of a loaded settings object; a
  // missing or malformed map seeds as empty (the resolver defaults
  // then show through the listing entries).
  function seedSkillMaps(raw) {
    const seeded = {};
    for (const consumer of CONSUMERS) {
      const map = raw && raw[consumer];
      seeded[consumer] = map && typeof map === "object"
        ? Object.assign({}, map) : {};
    }
    return seeded;
  }

  // One row per skill, in DOM order: the skill name, one enable
  // checkbox per consumer (Chat, Loop, Subagent — the per-consumer
  // ``skills.<consumer>`` settings maps), an origin badge, and the
  // description. All unchecked -> the row is visibly muted; a row
  // muted in one consumer stays readable in the others. Rows are
  // rebuilt from scratch on every render, so no per-row state
  // outlives a re-render.
  function renderSkills(entries) {
    const container = el.settingSkills;
    if (!container) return;
    container.innerHTML = "";
    for (const entry of entries) {
      const row = document.createElement("div");
      row.className = "skill-row";
      const name = document.createElement("span");
      name.className = "skill-name";
      name.textContent = entry.name;
      const origin = document.createElement("span");
      origin.className = "skill-origin";
      origin.textContent = entry.origin || "";
      const description = document.createElement("span");
      description.className = "skill-description";
      description.textContent = entry.description || "";
      row.appendChild(name);
      // One change listener per consumer column. Any toggle syncs the
      // WHOLE map from the rendered checkboxes (every row, every
      // column) so untouched rows land in the save payload with their
      // seeded value — an absent name would silently re-enable a
      // default-off skill (e.g. goal-drafting for the loop, or any
      // built-in for the subagent) on save.
      const boxes = CONSUMERS.map((consumer) => {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = consumerEnabled(entry, consumer);
        box.addEventListener("change", () => syncSkillsFromRows());
        label.appendChild(box);
        label.appendChild(document.createTextNode(
          consumer.charAt(0).toUpperCase() + consumer.slice(1)));
        row.appendChild(label);
        return box;
      });
      row.appendChild(origin);
      row.appendChild(description);
      updateSkillRowMuting(boxes);
      container.appendChild(row);
    }
  }

  // The per-consumer state for the multi-column rows lives in
  // ``state.skills = { chat: {...}, loop: {...}, subagent: {...} }``.
  // The listing entry
  // is the seeding source: the server marks each consumer's effective
  // default-disabled skills (e.g. goal-drafting off for the loop)
  // with an explicit false, so an unset checkbox never silently
  // re-enables a default-off skill on save.
  function consumerEnabled(entry, consumer) {
    const map = state.skills[consumer];
    if (map && typeof map === "object"
        && entry.name in map) {
      return Boolean(map[entry.name]);
    }
    return entry["enabled_" + consumer] !== false;
  }

  // Re-read every rendered row's checkboxes into ``state.skills`` and
  // refresh each row's muting (a row goes visibly muted when every one
  // of its consumers is off — after any toggle, not just at render).
  // The rows mirror the last listing plus the synthetic unresolvable
  // rows, in render order; the boxes are in CONSUMERS order.
  function syncSkillsFromRows() {
    if (!el.settingSkills) return;
    const rows = el.settingSkills.querySelectorAll(".skill-row");
    for (let i = 0; i < rows.length; i += 1) {
      const name = rows[i].querySelector(".skill-name").textContent;
      const boxes = rows[i].querySelectorAll("input");
      for (let c = 0; c < CONSUMERS.length; c += 1) {
        state.skills[CONSUMERS[c]][name] = boxes[c].checked;
      }
      updateSkillRowMuting(boxes);
    }
  }

  // A row is visibly muted only when every consumer is off.
  function updateSkillRowMuting(boxes) {
    const row = boxes[0].parentNode.parentNode;
    row.classList.toggle("disabled",
      boxes.every((box) => !box.checked));
  }

  // The listing plus any settings entries whose name is not currently
  // resolvable and is disabled for any consumer (so those entries
  // survive a save round-trip). The synthetic rows carry an explicit
  // enabled flag per consumer from the state map — false for the
  // consumer that disabled it, true for the others — so the
  // checkboxes show the persisted state.
  function mergeSkillEntries(entries) {
    const merged = (entries || []).slice();
    const known = new Set(merged.map((entry) => entry.name));
    for (const consumer of CONSUMERS) {
      const map = state.skills[consumer] || {};
      for (const [name, flag] of Object.entries(map)) {
        if (known.has(name) || flag) continue;
        known.add(name);
        const synthetic = { name: name, description: "", origin: "" };
        for (const column of CONSUMERS) {
          synthetic["enabled_" + column] = column === consumer ? false : true;
        }
        merged.push(synthetic);
      }
    }
    return merged;
  }

  // Seed the maps from the loaded settings (absent map -> empty: the
  // resolver defaults apply); the rendered rows come from the last
  // /api/skills listing (mergeSkillEntries keeps disabled names that
  // are no longer resolvable).
  function applyLoaded(rawSkills, entries) {
    state.skills = seedSkillMaps(rawSkills);
    renderSkills(mergeSkillEntries(entries));
  }

  // Every row contributes every column (a listed skill is explicitly
  // on or off per consumer, never "absent = default"), so the saved
  // maps are self-contained copies of the seeded state.
  function collectSkills() {
    const collected = {};
    for (const consumer of CONSUMERS) {
      collected[consumer] = Object.assign({}, state.skills[consumer]);
    }
    return collected;
  }

  return { state, applyLoaded, collectSkills };
}