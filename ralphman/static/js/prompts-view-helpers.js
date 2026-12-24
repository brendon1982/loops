"use strict";

// prompts-view-helpers.js — the shared pieces of the Prompts screen:
// the base-status resolution for a kind's chip and the tab labels.
// Kept separate from prompts-view.js so the screen stays inside the
// per-file size limit.

// Resolve one kind's base status from its catalog entry:
//   { source: "default" | "custom", stale: bool }
// "default" is the neutral chip (the base matches the built-in
// default); "custom" is the amber chip (a configured override). The
// stale flag marks a configured base whose text matches a known-stale
// generation — rendered as a distinct chip beside the base chip.
// Kinds whose base is built entirely by their builder (base source
// "builder") report null: no chip is rendered for them.
function promptsBaseInfo(kind, entry) {
  const base = (entry && entry.base) || null;
  if (!base) return null;
  if (!base.source || base.source === "builder") return null;
  return { source: base.source, stale: Boolean(base.stale) };
}

// The base-status chip element for one resolved base status (null
// when the kind has no base).
function baseChip(base) {
  if (!base) return null;
  const custom = base.source === "custom" || base.source === "setting";
  return h("span",
    { class: "status prompts-chip "
      + (custom ? "prompts-chip-custom" : "prompts-chip-default"),
      text: "base: " + base.source });
}

// The tab button labels.
function promptsTabLabel(tabId) {
  const LABELS = {
    structure: "Structure",
    current: "Current",
    default: "Default",
    diff: "Diff",
  };
  return LABELS[tabId] || tabId;
}
