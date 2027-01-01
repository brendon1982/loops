"use strict";

// prompts-text.js — the Prompts screen's text-tab renderers: the
// Structure tab (collapsible section rows over the catalog's section
// metadata) and the Current/Default tab (the full composed render,
// with the payload's sections rendered as blocks separated by light
// dividers).

// Provenance badges: a short label per known provenance shape, with
// the full provenance string kept as the badge's title. Unknown
// provenance renders with the full raw string as the label (the
// badge wraps inside its pill).
function promptsProvenanceBadge(section) {
  const provenance = section.provenance || "";
  return h("span",
    { class: "prompts-badge prompts-provenance",
      title: provenance,
      text: provenanceLabel(provenance) });
}

// The short badge vocabulary for the builders' known provenance
// strings. Checked in order; the first match wins. The full
// provenance string always stays in the badge's title attribute.
const PROVENANCE_VOCABULARY = [
  [/^settings?:\s*([\w.-]+)/i, (m) => "settings:" + m[1]],
  [/prompt_constants|BULK_KILL_RULE_TEXT|WORKTREE_CLAUSE/i,
    () => "constant"],
  [/shared\.prompts\./i, () => "settings"],
  [/prompt_files/i, () => "file"],
  [/tool registry|build_skill_listing|guidance_sections/i,
    () => "generated"],
  [/goal\/progress|run metadata|iteration count/i, () => "runtime"],
  [/split_brief|brief's context|brief context/i, () => "parent-authored"],
  [/caller-supplied/i, () => "runtime"],
  [/board DB/i, () => "board-db"],
];

// The short badge label for a provenance string. The builders'
// provenance values are human-readable strings; a recognized
// settings:/key reference or vocabulary match becomes the badge,
// and anything else renders the full raw string (the badge wraps
// inside its pill; the full string also stays in the title).
function provenanceLabel(provenance) {
  if (!provenance) return "unknown";
  for (const [pattern, label] of PROVENANCE_VOCABULARY) {
    const match = pattern.exec(provenance);
    if (match) return label(match);
  }
  return provenance;
}

// One Structure row: the head carries the section name, provenance
// badge, condition marker, and char count — never prompt text — and
// the collapsible body carries the section's full text exactly once
// (lazy-loaded via deps.onExpand; the catalog carries previews only).
// A collapsed row therefore shows zero prompt text.
function promptsStructureRow(section, index, deps) {
  const onExpand = deps.onExpand || null;
  const open = Boolean(deps.expanded) || index === 0;
  const body = h("pre", { class: "prompts-section-body",
    text: section.text || "" });
  const row = h("div", { class: "prompts-section-row" });
  const head = h("button",
    { class: "prompts-section-head prompts-expand" },
    h("div", { class: "prompts-section-meta" },
      h("span", { class: "prompts-section-name", text: headLabel(section) }),
      promptsProvenanceBadge(section),
      conditionMarker(section)));
  row.appendChild(head);
  row.appendChild(body);
  // makeToggle keeps aria-expanded in sync and routes the lazy body
  // load through its onExpand hook (called after the body shows).
  const toggle = makeToggle(head, body, {
    expanded: open,
    onExpand: async () => {
      if (!onExpand) return;
      const text = await onExpand(section.name);
      if (text) body.textContent = text;
    },
  });
  // The chevron follows the toggle state.
  const paintHead = () => {
    const nameEl = head.querySelector(".prompts-section-name");
    if (nameEl) {
      nameEl.textContent = (body.hidden ? "\u25b8 " : "\u25be ")
        + headLabel(section);
    }
  };
  head.addEventListener("click", paintHead);
  paintHead();
  if (open && onExpand) {
    // An initially-open row still lazy-loads its full body now, so
    // the text lands without any interaction.
    onExpand(section.name).then((text) => {
      if (text) body.textContent = text;
    });
  }
  return row;
}

// The expand head's label: the section name and char count. Render
// sections carry the full text (no chars field); catalog sections
// carry the count but only a preview.
function headLabel(section) {
  const chars = section.chars !== undefined
    ? section.chars : (section.text || "").length;
  return section.name + "  (" + chars + " chars)";
}

// The condition badge for one section, driven by the server-computed
// ``included`` boolean (the builder knows whether the condition holds;
// the client runs no prose heuristics). A section with no included
// flag reads as included. The badge renders even when the condition
// is absent — the identity row's "included" badge is the screen's
// statement that the section is part of the composed text.
function conditionMarker(section) {
  const included = section.included === undefined
    ? true : Boolean(section.included);
  const condition = section.condition || "";
  const label = included
    ? (condition ? "included: " + condition : "included")
    : "conditional: " + condition;
  return h("span",
    { class: "prompts-badge prompts-condition "
      + (included ? "prompts-condition-met" : "prompts-condition-unmet"),
      title: condition,
      text: label });
}

// The Structure tab body: one collapsible row per section; the first
// (base) section starts expanded.
function renderPromptsStructure(sections, deps) {
  const wrap = h("div", { class: "prompts-structure" });
  const list = sections || [];
  if (list.length === 0) {
    wrap.appendChild(h("span", { class: "meta", text: "No sections." }));
    return wrap;
  }
  list.forEach((section, index) => {
    // The first (base) section starts expanded (its lazy body load is
    // kicked off inside the row builder).
    wrap.appendChild(promptsStructureRow(section, index, deps || {}));
  });
  return wrap;
}

// The Current/Default tab body: one head line per message; when the
// message carries its sections (the payload's per-section metadata),
// each section renders as its own block with a light divider between
// blocks; otherwise the full text renders as one block. The blocks
// are visual separators only — the text itself is verbatim.
function renderPromptsRendered(render, variant) {
  const wrap = h("div", { class: "prompts-rendered" });
  if (!render) {
    wrap.appendChild(h("span", { class: "meta", text: "Not loaded." }));
    return wrap;
  }
  if (render.error) {
    wrap.appendChild(h("span", { class: "meta prompts-render-error",
      text: render.error }));
    return wrap;
  }
  const messages = render.messages || [];
  for (const message of messages) {
    const group = h("div", { class: "prompts-message" });
    group.appendChild(h("div", { class: "meta prompts-message-head",
      text: (message.name || message.role || "message")
        + "  (" + (message.text || "").length + " chars)" }));
    const sections = message.sections || [];
    if (sections.length > 0) {
      sections.forEach((section, index) => {
        if (index > 0) {
          group.appendChild(h("div",
            { class: "prompts-section-divider" }));
        }
        group.appendChild(h("pre",
          { class: "prompts-message-text prompts-section-block",
            text: section.text || "" }));
      });
    } else {
      group.appendChild(h("pre", { class: "prompts-message-text",
        text: message.text || "" }));
    }
    wrap.appendChild(group);
  }
  if (messages.length === 0) {
    wrap.appendChild(h("span", { class: "meta",
      text: "No " + variant + " render available." }));
  }
  return wrap;
}