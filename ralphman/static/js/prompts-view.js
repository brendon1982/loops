"use strict";

// Prompts screen: a read-only inventory of every prompt the server
// composes. The left column lists the prompt kinds (chat, loop,
// subagent, classifier, ask_agent) with a base-status chip from the
// catalog endpoint; the right pane shows the selected kind through
// four tabs — Structure, Current, Default, Diff (see
// prompts-text.js / prompts-diff.js for the
// tab renderers, prompts-view-helpers.js for the shared bits).
//
// Load-once + manual Refresh only: no SSE, no polling. The catalog is
// fetched on first show and on every Refresh click; the full renders
// are lazy-fetched per kind/tab/variant and cached in state so
// re-selecting a kind or tab never refetches. Everything on this
// screen is read-only: no edit, save, or reset controls.
//
// The loop kind additionally renders a base-resolution cascade strip
// above the tabs (board DB layer -> loopPrompt setting -> built-in
// default, with the winning layer marked). The selected kind is
// deep-linkable through the URL hash ("#prompts/loop").

// The tab ids in display order.
const PROMPTS_TABS = ["structure", "current", "default", "diff"];

// The hash segment that selects a kind on this view. The hash is read
// and written without its leading "#" ("prompts/<kind>"; a bare
// "prompts" or an unknown kind selects the first catalog kind once
// loaded).
const PROMPTS_HASH_PREFIX = "prompts";

// The kind's display name. The catalog is the source of truth for
// which kinds exist; this only supplies the human label.
function promptsKindLabel(kind) {
  const LABELS = {
    chat: "Chat turn",
    loop: "Loop iteration",
    subagent: "Subagent run",
    classifier: "Classifier / title",
    ask_agent: "Ask-agent message",
  };
  return LABELS[kind] || kind;
}

function createPromptsViewModule(deps) {
  const { api } = deps;

  const el = {
    kindList: byId("prompts-kind-list"),
    filter: byId("prompts-filter"),
    filterCount: byId("prompts-filter-count"),
    detailTitle: byId("prompts-detail-title"),
    generated: byId("prompts-generated"),
    refresh: byId("btn-refresh-prompts"),
    cascade: byId("prompts-cascade"),
    tabs: byId("prompts-tabs"),
    body: byId("prompts-tab-body"),
  };

  const state = {
    loaded: false,
    catalog: null,          // the last catalog payload (kinds map)
    kinds: [],              // kind names in catalog order
    selected: null,         // the currently selected kind
    tab: "structure",       // the currently selected tab id
    filter: "",             // the kind-list filter needle
    // Fetch caches (never invalidated except by Refresh):
    renders: {},            // kind -> variant -> render payload
    // Sections metadata per variant: "kind:variant" -> sections
    // array (from that variant's render).
    sections: {},
  };

  // -- catalog -----------------------------------------------------------

  // Fetch the catalog and render the kind list. On Refresh this also
  // clears the render caches so the detail pane refetches fresh text.
  async function refresh() {
    state.renders = {};
    state.sections = {};
    let data;
    try {
      data = await api.promptsCatalog();
    } catch (err) {
      // A failed fetch must not leave a previous detail render under
      // the error row: clear the pane and hide the cascade strip.
      renderEmptyItem(el.kindList, "empty error", err.message);
      clear(el.body);
      el.cascade.hidden = true;
      el.body.appendChild(h("span", { class: "meta prompts-render-error",
        text: err.message }));
      state.loaded = true;
      return;
    }
    state.catalog = data || { kinds: {} };
    state.kinds = Object.keys(state.catalog.kinds || {});
    state.loaded = true;
    // Mirrors the Health view's "Snapshot" convention; the catalog
    // fetch just completed, so the snapshot is "just now".
    el.generated.textContent = "Snapshot just now";
    // Keep the current selection if it survived the refetch, else the
    // first kind.
    if (!state.selected || !state.kinds.includes(state.selected)) {
      state.selected = state.kinds[0] || null;
    }
    renderKindList();
    renderDetail();
  }

  // -- left column: the kind list -----------------------------------------

  // Case-insensitive "contains" filter over the kind name and label
  // (the events view's filter pattern); filtering never refetches.
  function visibleKinds() {
    if (!state.filter) return state.kinds;
    return state.kinds.filter((kind) =>
      (kind + " " + promptsKindLabel(kind)).toLowerCase()
        .includes(state.filter));
  }

  function renderKindList() {
    const kinds = visibleKinds();
    // Remember whether focus sits on a kind row BEFORE clearing: the
    // clear detaches the focused row, and a detached node's parent chain
    // no longer reaches the list, so the check has to run first. The
    // keyboard user's focus is restored onto the selected row after the
    // re-render (otherwise it falls to the body).
    const active = typeof document !== "undefined" ? document.activeElement : null;
    let hadRowFocus = false;
    if (active) {
      for (let node = active; node; node = node.parentNode) {
        if (node === el.kindList) {
          hadRowFocus = active.hasClass("prompts-kind-row");
          break;
        }
      }
    }
    clear(el.kindList);
    const count = el.filterCount;
    if (count) {
      count.textContent = state.filter
        ? kinds.length + " of " + state.kinds.length + " kinds" : "";
    }
    if (kinds.length === 0) {
      renderEmptyItem(el.kindList, "empty",
        state.filter ? "No kinds match \"" + state.filter + "\"."
          : "No prompt kinds.");
      return;
    }
    // Plain appendChild per row (no fragment): the fake DOM in the test
    // harness only moves fragment children on insertBefore.
    for (const kind of kinds) {
      el.kindList.appendChild(buildKindRow(kind));
    }
    if (hadRowFocus) {
      const selected = [...el.kindList.children]
        .find((row) => row.hasClass("selected")) || el.kindList.children[0];
      if (selected) selected.focus();
    }
  }

  // One kind row: the label plus the base-status chip (default =
  // neutral, custom = amber, plus a distinct stale chip when the
  // catalog reports a known-stale configured base).
  function buildKindRow(kind) {
    const entry = (state.catalog && state.catalog.kinds[kind]) || {};
    const base = promptsBaseInfo(kind, entry);
    const selected = kind === state.selected;
    const chip = baseChip(base);
    const chips = chip ? [chip] : [];
    if (base && base.stale) chips.push(h("span",
      { class: "status prompts-chip prompts-chip-stale", text: "stale" }));
    const row = h("li",
      { class: "prompts-kind-row card-row interact-card"
        + (selected ? " selected" : "") },
      h("span", { class: "prompts-kind-name", text: promptsKindLabel(kind) }),
      h("span", { class: "prompts-kind-chips" }, ...chips));
    // Keyboard activation: the row is focusable and Enter/Space
    // select it like a click.
    row.setAttribute("tabindex", "0");
    row.addEventListener("click", () => selectKind(kind));
    row.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        selectKind(kind);
      }
    });
    return row;
  }

  // -- right pane: the cascade strip, tabs, and tab body -------------------

  // The loop kind's cascade payload; null for other kinds.
  function cascadeOf(kind) {
    const entry = (state.catalog && state.catalog.kinds[kind]) || {};
    return entry.cascade || null;
  }

  function renderDetail() {
    const kind = state.selected;
    if (!kind) {
      el.detailTitle.textContent = "Prompt";
      clear(el.body);
      return;
    }
    el.detailTitle.textContent = promptsKindLabel(kind);
    renderCascade(kind);
    renderTabs(kind);
    renderTabBody(kind);
  }

  // The base-resolution cascade strip: shown for kinds whose catalog
  // entry carries a layered cascade (the loop kind today), hidden
  // otherwise.
  function renderCascade(kind) {
    const cascade = cascadeOf(kind);
    clear(el.cascade);
    if (!cascade || !cascade.layers) {
      el.cascade.hidden = true;
      return;
    }
    el.cascade.hidden = false;
    el.cascade.appendChild(buildCascade(cascade));
  }

  // The tab cluster: one button per tab; the selected one carries the
  // active class and the aria-selected state.
  function renderTabs(kind) {
    clear(el.tabs);
    for (const tabId of PROMPTS_TABS) {
      const active = tabId === state.tab;
      const button = h("button",
        { class: "prompts-tab" + (active ? " active" : ""),
          text: promptsTabLabel(tabId) },
        null);
      button.setAttribute("role", "tab");
      button.setAttribute("id", "prompts-tab-" + tabId);
      button.setAttribute("aria-controls", "prompts-tab-body");
      if (active) button.setAttribute("aria-selected", "true");
      else button.setAttribute("aria-selected", "false");
      button.addEventListener("click", () => selectTab(tabId));
      el.tabs.appendChild(button);
    }
  }

  // Render the selected kind's selected tab into the body. Current /
  // Default / Diff need the kind's full render payloads (lazy-fetched,
  // then cached); Structure needs the section metadata the render
  // carries (same fetch).
  async function renderTabBody(kind) {
    clear(el.body);
    if (!kind) return;
    // Placeholder while the tab's payload is fetched or cached: the
    // body is never blank during a fetch.
    el.body.appendChild(h("span", { class: "meta prompts-loading",
      text: "Loading\u2026" }));
    if (state.tab === "structure") {
      // Structure renders from the sections metadata; fetch the
      // current-variant render for it (cached).
      const sections = await ensureSections(kind, "current");
      if (state.selected !== kind || state.tab !== "structure") return;
      clear(el.body);
      el.body.appendChild(renderPromptsStructure(sections, {
        onExpand: (name) => ensureSectionBody(kind, name),
      }));
      return;
    }
    const variant = state.tab === "current" ? "current" : "default";
    if (state.tab === "diff") {
      // The diff needs both variants; unchanged sections collapse.
      const [current, fallback] = await Promise.all([
        ensureRender(kind, "current"), ensureRender(kind, "default"),
      ]);
      if (state.selected !== kind || state.tab !== "diff") return;
      clear(el.body);
      el.body.appendChild(renderPromptsDiff(current, fallback));
      return;
    }
    const render = await ensureRender(kind, variant);
    // Guard against a selection/tab switch while awaiting the fetch:
    // the kind must still be selected and the tab still one this branch
    // renders (current/default — not switched to structure/diff).
    if (state.selected !== kind) return;
    if (state.tab !== "current" && state.tab !== "default") return;
    clear(el.body);
    el.body.appendChild(renderPromptsRendered(render, variant));
  }

  // The full render for one kind+variant (cached). Returns null on a
  // failed fetch (the caller renders the error line).
  async function ensureRender(kind, variant) {
    const key = kind + ":" + variant;
    if (state.renders[key]) return state.renders[key];
    let render;
    try {
      render = await api.promptsRender(kind, variant);
    } catch (err) {
      render = { kind, variant, error: err.message, messages: [] };
    }
    state.renders[key] = render;
    if (render.messages && render.messages.length
        && render.messages[0].sections) {
      // The system message carries its section metadata; remember it
      // under the variant so each variant's Structure data stays its
      // own.
      const cacheKey = kind + ":" + variant;
      state.sections[cacheKey] = state.sections[cacheKey]
        || render.messages[0].sections;
    }
    return render;
  }

  // The sections metadata for one kind under one variant (cached).
  async function ensureSections(kind, variant) {
    const render = await ensureRender(kind, variant);
    const cached = state.sections[kind + ":" + variant];
    if (cached) return cached;
    const first = (render.messages || [])[0];
    return (first && first.sections) || [];
  }

  // The full text of one named section from the kind's current render
  // (the system message's sections); "" when the section is unknown.
  function sectionTextOf(kind, name) {
    const sections = state.sections[kind + ":current"] || [];
    const section = sections.find((s) => s.name === name);
    return section ? (section.text || "") : "";
  }

  // Lazy-fetch the section body the Structure tab reveals on expand:
  // the catalog carries previews only, so the first expand fetches the
  // kind's current-variant render (cached) to get the full section
  // texts.
  async function ensureSectionBody(kind, name) {
    await ensureRender(kind, "current");
    return sectionTextOf(kind, name);
  }

  // -- selection -----------------------------------------------------------

  function selectKind(kind) {
    if (state.selected === kind) return;
    state.selected = kind;
    writeHash();
    renderKindList();
    renderDetail();
  }

  function selectTab(tabId) {
    if (state.tab === tabId) return;
    state.tab = tabId;
    renderDetail();
  }

  // Deep-linkable selection: "#prompts/<kind>" is always written, so
  // re-entering the view (or navigating away and back) mirrors the
  // selected kind in the URL.
  function writeHash() {
    if (typeof location === "undefined") return;
    location.hash = "#" + (state.selected
      ? PROMPTS_HASH_PREFIX + "/" + state.selected : "prompts");
  }

  // -- wiring ----------------------------------------------------------------

  function wire() {
    if (el.refresh && !el.refresh.querySelector(".icon")) {
      el.refresh.innerHTML = icon("arrow-path") + el.refresh.innerHTML;
    }
    el.refresh.addEventListener("click", refresh);
    if (el.filter) {
      // The typed value is the source of truth (the events view's
      // filter pattern); Escape clears the box and the filter.
      el.filter.addEventListener("input", () => {
        state.filter = (el.filter.value || "").trim().toLowerCase();
        renderKindList();
      });
      el.filter.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") {
          el.filter.value = "";
          state.filter = "";
          renderKindList();
        }
      });
    }
  }

  // First show: honour a "#prompts/<kind>" deep link (the kind may not
  // be known until the catalog loads, so the hash is consulted again
  // after the fetch) and load the catalog once.
  function onShow() {
    if (!state.loaded) {
      refresh().then(() => {
        const deep = kindFromHash();
        if (deep && state.kinds.includes(deep) && deep !== state.selected) {
          selectKind(deep);
        }
      });
    } else {
      const deep = kindFromHash();
      if (deep && state.kinds.includes(deep) && deep !== state.selected) {
        selectKind(deep);
      }
    }
  }

  function kindFromHash() {
    if (typeof location === "undefined" || !location.hash) return null;
    const hash = (location.hash || "").replace(/^#/, "");
    if (hash !== "prompts" && !hash.startsWith(PROMPTS_HASH_PREFIX + "/")) {
      return null;
    }
    const kind = hash.slice(PROMPTS_HASH_PREFIX.length + 1);
    return kind || null;
  }

  return { refresh, wire, onShow, state, selectKind, selectTab };
}

// Registration (registry.js): load-once + manual Refresh. The boot-time
// refresh is the same guarded load-once call as onShow's
// (state.loaded makes it a no-op after the first fetch), so the first
// show never double-fetches. No intervals, no SSE.
registerView("prompts", createPromptsViewModule, {
  viewId: "prompts-view",
  refresh: (mod) => { if (!mod.state.loaded) mod.refresh(); },
  onShow: (mod) => mod.onShow(),
});
