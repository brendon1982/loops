"use strict";

// Shared fixtures and boot helpers for the Prompts screen test files
// (prompts-view-nav, prompts-view-list, prompts-view-tabs,
// prompts-diff). Fixtures mirror the real /api/prompts payloads:
// catalog entries carry light section metadata (name, provenance,
// condition, chars, preview) plus per-kind cascade info; per-kind
// renders carry the full message texts (messages[0].sections holds
// the system message's section metadata for chat/loop/subagent).

const { buildDom, installFetch } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

// -- fixtures --------------------------------------------------------------

// The chat kind's three sections. "identity" is unconditional and
// included; "workspace" is conditional and NOT included in this
// render (the server computes `included`); the third is unconditional
// and included.
function chatSections() {
  return [
    { name: "identity",
      provenance: "ralphman.chat_engine.prompt_constants (mode variant)",
      condition: "always", included: true, chars: 120,
      preview: "You are Ralph, an" },
    { name: "workspace",
      provenance: "settings:chatSystemPrompt",
      condition: "when a workspace context is configured",
      included: false, chars: 200, preview: "Workspace notes follow..." },
    { name: "tool_specs",
      provenance: "generated from the tool registry",
      condition: null, included: true, chars: 80,
      preview: "Available tools:" },
  ];
}

function loopSections() {
  return [
    { name: "identity",
      provenance: "ralphman.loop_prompts loop identity text",
      condition: "always", included: true, chars: 90,
      preview: "You are in a loop" },
  ];
}

function loopSectionTexts() {
  return ["You are in a loop iteration. Finish the current goal step."];
}

// The chat render's full section texts per variant: identical except
// the "workspace" section, which differs on the default variant.
function chatSectionTexts(variant) {
  return chatRender(variant || "current").messages[0].sections
    .map((s) => s.text);
}

// The catalog payload: five kinds in order. chat resolves to a
// configured setting (amber chip), loop to its winning setting layer
// (amber chip + cascade strip), the rest carry no base cascade (no
// chip, no strip).
function catalogFixture() {
  return {
    kinds: {
      chat: {
        sections: chatSections(),
        cascade: { source: "setting", configured: true,
          chars: 200, stale: false },
        total_chars: 400, joined_chars: 404,
      },
      loop: {
        sections: loopSections(),
        cascade: {
          layers: [
            { name: "board_db", source: "board DB loop_config",
              present: false, dropped: true,
              note: "no loop_config row for this workspace" },
            { name: "setting", source: "loopPrompt setting",
              present: true, chars: 60 },
            { name: "default",
              source: "shared.prompts.DEFAULT_PROMPT", chars: 200 },
          ],
          winning: "setting", stale: false,
        },
        total_chars: 90, joined_chars: 90,
      },
      subagent: { sections: [], cascade: { source: "builder" },
        total_chars: 0, joined_chars: 0 },
      classifier: { sections: [], cascade: { source: "builder" },
        total_chars: 0, joined_chars: 0 },
      ask_agent: { sections: [], cascade: { source: "builder" },
        total_chars: 0, joined_chars: 0 },
    },
  };
}

// The chat render payload for one variant. Default differs from
// current in the "workspace" section's text (the diff tab exercises
// one unchanged and one changed section).
function chatRender(variant) {
  const sections = chatSections().map((section, index) => ({
    name: section.name, provenance: section.provenance,
    condition: section.condition, included: section.included,
    text: index === 1 && variant === "default"
      ? "Workspace notes follow: the default workspace text."
      : section.preview,
  }));
  return {
    kind: "chat", variant,
    messages: [{
      role: "system", name: "system_prompt",
      text: sections.map((s) => s.text).join("\n\n"),
      provenance: "composed by the builder's section recipe",
      condition: "always",
      sections,
    }],
  };
}

function loopRender(variant) {
  const sections = loopSections().map((section, index) => ({
    name: section.name, provenance: section.provenance,
    condition: section.condition, included: section.included,
    text: loopSectionTexts()[index],
  }));
  return {
    kind: "loop", variant,
    messages: [{
      role: "system", name: "system_prompt",
      text: sections.map((s) => s.text).join("\n\n"),
      provenance: "composed by the builder's section recipe",
      condition: "always",
      sections,
    }],
  };
}

// The default fetch routes: the catalog plus every kind's current and
// default renders.
function defaultRoutes() {
  return [
    { method: "GET", url: "/api/prompts", body: catalogFixture() },
    { method: "GET",
      url: /^\/api\/prompts\/chat\?variant=current/,
      body: () => chatRender("current") },
    { method: "GET",
      url: /^\/api\/prompts\/chat\?variant=default/,
      body: () => chatRender("default") },
    { method: "GET",
      url: /^\/api\/prompts\/loop\?variant=current/,
      body: () => loopRender("current") },
    { method: "GET",
      url: /^\/api\/prompts\/loop\?variant=default/,
      body: () => loopRender("default") },
  ];
}

// -- boot --------------------------------------------------------------------

let dom, ctx, mod, fetchCalls;

// Boot the page and the Prompts view over the given fetch routes.
// Pass { hash } to simulate a deep link ("#prompts/loop"). Returns
// { dom, ctx, mod, fetchCalls, settle }; settle() waits for every
// pending fetch chain (and the DOM updates it schedules) to finish.
function setup(routes, opts) {
  dom = buildDom(INDEX_HTML);
  ctx = loadClientModules();
  ctx.document = dom;
  if (opts && opts.hash) ctx.location.hash = opts.hash;
  fetchCalls = installFetch(routes || defaultRoutes());
  mod = ctx.createPromptsViewModule({ api: ctx.api });
  mod.wire();
  mod.onShow();
  const settle = async () => {
    // Several real-timer ticks: each fetch is an await, plus the
    // lazy section-body chain on first structure render.
    for (let i = 0; i < 8; i++) {
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
  };
  return { dom, ctx, mod, fetchCalls, settle };
}

// The rendered kind rows, skipping the empty/error placeholder <li>.
function kindRows() {
  return [...dom.getElementById("prompts-kind-list").children]
    .filter((li) => !li.hasClass("empty"));
}

// The tab buttons, in display order.
function tabButtons() {
  return [...dom.getElementById("prompts-tabs").children]
    .filter((b) => b.tagName === "BUTTON");
}

// The tab whose aria-selected is "true".
function activeTab() {
  return tabButtons().find((b) => b.getAttribute("aria-selected") === "true");
}

module.exports = {
  INDEX_HTML, catalogFixture, chatSections, chatSectionTexts,
  chatRender, loopRender, defaultRoutes,
  setup, kindRows, tabButtons, activeTab,
};
