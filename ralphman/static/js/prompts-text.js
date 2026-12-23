"use strict";

// prompts-text.js — the Prompts screen's text-tab renderers: the
// Structure tab (collapsible section rows over the catalog's section
// metadata) and the Current/Default tab (the full composed render
// with light section-boundary markers).

// Provenance badges: a short label per known provenance shape, with
// the full provenance string kept as the badge's title. Unknown
// provenance renders with its raw string as the label.
function promptsProvenanceBadge(section) {
  const provenance = section.provenance || "";
  return h("span",
    { class: "prompts-badge prompts-provenance",
      title: provenance,
      text: provenanceLabel(provenance) });
}

// The short badge label for a provenance string. The builders'
// provenance values are human-readable strings; the first word (or a
// recognized settings:/board-db key reference) is the badge.
function provenanceLabel(provenance) {
  if (!provenance) return "unknown";
  const settings = /^settings?:\s*([\w.-]+)/i.exec(provenance);
  if (settings) return "settings:" + settings[1];
  const first = provenance.split(/[\s(:]/)[0];
  return first.length <= 24 ? first : provenance.slice(0, 24) + "...";
}

// One Structure row: the section name, provenance badge, condition
// marker (with whether it is currently satisfied), char count, and a
// preview line. Expanding the row lazy-loads the section's full body
// (the catalog carries previews only) via onExpand; collapsing again
// keeps the loaded body.
function promptsStructureRow(section, index, deps) {
  const onExpand = deps.onExpand || null;
  const satisfied = conditionSatisfied(section.condition);
  const open = Boolean(deps.expanded) || index === 0;
  const preview = section.preview || section.text || "";
  const body = h("pre", { class: "prompts-section-body", hidden: !open },
    preview);
  const row = h("div", { class: "prompts-section-row" });
  const head = h("button",
    { class: "prompts-section-head prompts-expand" });
  const meta = h("div", { class: "prompts-section-meta" },
    promptsProvenanceBadge(section),
    conditionMarker(section.condition, satisfied),
    h("span", { class: "meta prompts-section-preview", text: preview }));
  row.appendChild(head);
  row.appendChild(meta);
  row.appendChild(body);
  head.addEventListener("click", async () => {
    const wasOpen = !body.hidden;
    if (!wasOpen && onExpand) {
      // Lazy-load the full section body the first time it opens.
      const text = await onExpand(section.name);
      if (text) body.textContent = text;
    }
    body.hidden = wasOpen;
    head.textContent = (body.hidden ? "\u25b8 " : "\u25be ")
      + headLabel(section);
  });
  head.textContent = (open ? "\u25be " : "\u25b8 ") + headLabel(section);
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

// Whether a section's condition string indicates it is currently
// included in the render. The builders mark conditional sections
// ("when <condition>"); a condition that is absent, "always", or
// non-conditional reads as satisfied.
function conditionSatisfied(condition) {
  if (!condition) return true;
  const text = String(condition).toLowerCase();
  if (text.includes("always") || text.includes("unconditional")) return true;
  if (text.startsWith("when ") || text.startsWith("if ")) return false;
  return true;
}

function conditionMarker(condition, satisfied) {
  if (!condition) return null;
  return h("span",
    { class: "prompts-badge prompts-condition "
      + (satisfied ? "prompts-condition-met" : "prompts-condition-unmet"),
      title: condition,
      text: (satisfied ? "included: " : "conditional: ") + condition });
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

// The Current/Default tab body: the render's message texts with light
// section-boundary markers between the joined sections. The boundary
// markers are visual separators only — the text itself is verbatim.
function renderPromptsRendered(render, variant, sectionText) {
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
    wrap.appendChild(h("div", { class: "prompts-message" },
      h("div", { class: "meta prompts-message-head",
        text: (message.name || message.role || "message")
          + "  (" + (message.text || "").length + " chars)" }),
      h("pre", { class: "prompts-message-text",
        text: message.text || "" })));
  }
  if (messages.length === 0) {
    wrap.appendChild(h("span", { class: "meta",
      text: "No " + variant + " render available." }));
  }
  return wrap;
}
