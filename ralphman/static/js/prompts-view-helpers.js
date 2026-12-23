"use strict";

// prompts-view-helpers.js — the shared pieces of the Prompts screen:
// the base-status resolution for a kind's chip, the cascade strip
// builder, and the tab labels. Kept separate from prompts-view.js so
// the screen stays inside the per-file size limit.

// Resolve one kind's base status from its catalog entry:
//   { source: "default" | "custom", stale: bool }
// "default" is the neutral chip (the base matches the built-in
// default); "custom" is the amber chip (a configured override). The
// stale flag marks a configured base whose text matches a known-stale
// generation — rendered as a distinct chip beside the base chip.
// Kinds whose base is built entirely by their builder (cascade
// source "builder") report null: no chip is rendered for them.
function promptsBaseInfo(kind, entry) {
  const cascade = (entry && entry.cascade) || null;
  if (!cascade) return null;
  if (cascade.source) {
    // The chat kind's cascade: a single resolved source. "builder"
    // means there is no configured base to report on.
    if (cascade.source === "builder") return null;
    return { source: cascade.source, stale: Boolean(cascade.stale) };
  }
  if (cascade.winning) {
    // The loop kind's cascade: the winning layer is the base source.
    return { source: cascade.winning, stale: Boolean(cascade.stale) };
  }
  return null;
}

// The base-status chip element for one resolved base status (null
// when the kind has no base cascade).
function baseChip(base) {
  if (!base) return null;
  const custom = base.source === "custom" || base.source === "setting";
  return h("span",
    { class: "status prompts-chip "
      + (custom ? "prompts-chip-custom" : "prompts-chip-default"),
      text: "base: " + base.source });
}

// The loop kind's base-resolution cascade strip: one row per layer
// (board DB -> setting -> default), each marked with its source,
// presence, and — on the winning layer — the win marker. Dropped
// layers render struck through with their note.
function buildCascade(cascade) {
  const wrap = h("div", { class: "prompts-cascade-rows" });
  for (const layer of cascade.layers || []) {
    const winning = !layer.dropped && layer.name === cascade.winning;
    const classes = ["prompts-cascade-layer"];
    if (layer.dropped) classes.push("prompts-cascade-dropped");
    if (winning) classes.push("prompts-cascade-winning");
    const row = h("div", { class: classes.join(" ") },
      h("span", { class: "prompts-cascade-name", text: layer.name }),
      h("span", { class: "meta", text: layer.source || "" }));
    if (layer.dropped) {
      row.appendChild(h("span",
        { class: "prompts-cascade-note", text: layer.note || "dropped" }));
    } else if (winning) {
      row.appendChild(h("span",
        { class: "prompts-cascade-win", text: "wins" }));
      if (layer.name === "setting" && layer.chars !== undefined) {
        row.appendChild(h("span",
          { class: "meta", text: layer.chars + " chars" }));
      }
    } else {
      row.appendChild(h("span",
        { class: "meta",
          text: layer.present ? "configured" : "not configured" }));
    }
    wrap.appendChild(row);
  }
  if (cascade.stale) {
    wrap.appendChild(h("div", { class: "prompts-cascade-stale" },
      "The configured base matches a known-stale generation."));
  }
  return wrap;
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
