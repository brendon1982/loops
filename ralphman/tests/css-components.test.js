"use strict";

// Structural tests for the shared CSS layer: the design tokens in
// base.css, the shared pattern classes in components.css, and the
// sheet wiring in BOTH page assemblies (head.html, control_head.html).
// The fake DOM ignores CSS, so like css.test.js these tests assert on
// the stylesheets and the partial sources directly.

const { describe, it, expect, run } = require("./harness.js");
const fs = require("fs");
const path = require("path");

const STATIC_DIR = path.join(__dirname, "..", "static");
const CSS_DIR = path.join(STATIC_DIR, "css");

function readCss(name) {
  return fs.readFileSync(path.join(CSS_DIR, name), "utf-8");
}

// The stylesheet hrefs a head partial loads, in load order.
function partialStylesheets(partial) {
  const html = fs.readFileSync(path.join(STATIC_DIR, "partials", partial), "utf-8");
  const hrefs = [];
  const linkRe = /<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/g;
  let m;
  while ((m = linkRe.exec(html)) !== null) hrefs.push(m[1]);
  return hrefs.map((href) => path.basename(href));
}

// Finds the body of a selector rule, e.g. ruleBody(css, ".view"). For a
// grouped selector ("A, B { ... }") pass the last member: the body
// belongs to the selector immediately before the brace.
function ruleBody(css, selector) {
  const re = new RegExp(
    "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
    "\\s*\\{([^}]*)\\}", "m");
  const m = re.exec(css);
  return m ? m[1] : null;
}

describe("page assemblies load the shared layer", () => {
  it("both partials load components.css immediately after base.css", () => {
    // components.css consumes the :root palette tokens, so it must
    // land after base.css; it must land before the view sheets that
    // build on it, which the immediate-after position also guarantees.
    for (const partial of ["head.html", "control_head.html"]) {
      const sheets = partialStylesheets(partial);
      expect(sheets[0]).toBe("base.css");
      expect(sheets[1]).toBe("components.css");
    }
  });
});

describe("base.css design tokens", () => {
  const base = readCss("base.css");
  const root = ruleBody(base, ":root");

  it("defines the shared floating-surface tokens", () => {
    expect(root).toBeTruthy();
    // The dialog backdrop, the popover/card shadow, and the dialog
    // shadow — the values the view sheets already use inline.
    expect(root).toContain("--overlay-bg: rgba(0, 0, 0, 0.55)");
    expect(root).toContain("--shadow-pop: 0 6px 20px rgba(0, 0, 0, 0.45)");
    expect(root).toContain("--shadow-dialog: 0 8px 30px rgba(0, 0, 0, 0.4)");
  });

  it("keeps the existing palette tokens unchanged", () => {
    // Migration onto the shared layer must not shift the palette.
    expect(root).toContain("--bg: #14161a");
    expect(root).toContain("--panel: #1e2128");
    expect(root).toContain("--border: #333844");
    expect(root).toContain("--text: #e6e8ec");
    expect(root).toContain("--muted: #9aa1ad");
    expect(root).toContain("--accent: #4f8cff");
    expect(root).toContain("--danger: #e05555");
    expect(root).toContain("--warn: #e0a03c");
    expect(root).toContain("--ok: #43c06a");
    expect(root).toContain("--hover-bg: #262b34");
    expect(root).toContain("--selected-bg: #2b3342");
    expect(root).toContain("--selected-border: #3a4356");
    expect(root).toContain("--tool-bg: #23282f");
    expect(root).toContain("--assistant-accent: #d8a53f");
  });
});

describe("components.css shared pattern classes", () => {
  const css = readCss("components.css");

  it("defines .input-field with the shared control box and focus treatment", () => {
    const body = ruleBody(css, ".input-field");
    expect(body).toBeTruthy();
    expect(body).toContain("background: var(--bg)");
    expect(body).toContain("color: var(--text)");
    expect(body).toContain("border: 1px solid var(--border)");
    expect(body).toContain("border-radius: 6px");
    expect(body).toContain("padding: 0.35rem 0.5rem");
    const focus = ruleBody(css, ".input-field:focus");
    expect(focus).toBeTruthy();
    expect(focus).toContain("outline: none");
    expect(focus).toContain("border-color: var(--accent)");
  });

  it("defines .inset-card with the scrollable inset surface chrome", () => {
    const body = ruleBody(css, ".inset-card");
    expect(body).toBeTruthy();
    expect(body).toContain("background: var(--bg)");
    expect(body).toContain("border: 1px solid var(--border)");
    expect(body).toContain("border-radius: 8px");
    expect(body).toContain("padding: 10px");
    // The class owns box chrome only: flex/overflow sizing varies by
    // surface and stays with the caller.
    expect(body).not.toContain("flex");
    expect(body).not.toContain("overflow");
  });

  it("defines the rail idiom with token-driven hover and selected states", () => {
    const rail = ruleBody(css, ".rail");
    expect(rail).toBeTruthy();
    expect(rail).toContain("display: flex");
    expect(rail).toContain("flex-wrap: wrap");
    const pill = ruleBody(css, ".rail-pill");
    expect(pill).toBeTruthy();
    expect(pill).toContain("border: 1px solid var(--border)");
    // The hover/selected colours must consume the palette tokens, not
    // restated hex literals (the drift this class centralizes).
    expect(ruleBody(css, ".rail-pill:hover")).toContain("background: var(--hover-bg)");
    const selected = ruleBody(css, ".rail-pill.selected");
    expect(selected).toBeTruthy();
    expect(selected).toContain("background: var(--selected-bg)");
    expect(selected).toContain("border-color: var(--accent)");
  });

  it("defines .popover with the shared floating-panel chrome", () => {
    const body = ruleBody(css, ".popover");
    expect(body).toBeTruthy();
    expect(body).toContain("background: var(--panel)");
    expect(body).toContain("border: 1px solid var(--border)");
    expect(body).toContain("border-radius: 8px");
    expect(body).toContain("box-shadow: var(--shadow-pop)");
  });

  it("defines the tab row with the active-tab connection to content", () => {
    const tab = ruleBody(css, ".tab");
    expect(tab).toBeTruthy();
    expect(tab).toContain("border-radius: 6px 6px 0 0");
    expect(tab).toContain("border-bottom: none");
    const active = ruleBody(css, ".tab.active");
    expect(active).toBeTruthy();
    expect(active).toContain("background: var(--bg)");
    expect(active).toContain("color: var(--text)");
    expect(ruleBody(css, ".tab-row")).toContain("flex: none");
  });

  it("defines .status-line with the muted line idiom and colour modifiers", () => {
    const body = ruleBody(css, ".status-line");
    expect(body).toBeTruthy();
    expect(body).toContain("margin: 0.4rem 0 0");
    expect(body).toContain("font-size: 0.8rem");
    expect(body).toContain("color: var(--muted)");
    expect(body).toContain("min-height: 1em");
    expect(ruleBody(css, ".status-line.error")).toContain("color: var(--danger)");
    expect(ruleBody(css, ".status-line.warning")).toContain("color: var(--warn)");
  });

  it("defines the severity left-border modifiers with the shared 3px width", () => {
    // Defined in lists.css, after the row-chrome rules: a card row's
    // chrome carries a full border shorthand that would otherwise
    // repaint the edge, and lists.css loads after this sheet so it
    // wins the equal-specificity tie.
    const lists = readCss("lists.css");
    for (const [selector, token] of [
      [".item-list li.severity-left-warning", "--warn"],
      [".item-list li.severity-left-error", "--danger"],
      [".item-list li.severity-left-ok", "--ok"],
    ]) {
      const body = ruleBody(lists, selector);
      expect(body).toBeTruthy();
      expect(body).toContain("border-left: 3px solid var(" + token + ")");
    }
  });

  it("defines .card-row as the single out-specifying display flip", () => {
    // The selector exists once to beat .item-list li (0,1,1): a bare
    // .card-row loses the cascade. Every card-row builder adds the
    // class; the non-clickable opt-out flips the cursor back.
    const body = ruleBody(css, ".item-list li.card-row");
    expect(body).toBeTruthy();
    expect(body).toContain("display: block");
    expect(ruleBody(css, ".item-list li.card-row.cursor-default"))
      .toContain("cursor: default");
  });

  it("defines .container-well as the dark list container", () => {
    // The well chrome plus the flex-column sizing live here once, so
    // a list of cards sits in a distinct dark scroll area instead of
    // scrolling bare on the panel.
    const body = ruleBody(css, ".container-well");
    expect(body).toBeTruthy();
    expect(body).toContain("background: var(--bg)");
    expect(body).toContain("border: 1px solid var(--border)");
    expect(body).toContain("border-radius: 8px");
    expect(body).toContain("padding: 0.5rem");
    expect(body).toContain("flex: 1");
    expect(body).toContain("min-height: 0");
    expect(body).toContain("display: flex");
    expect(body).toContain("flex-direction: column");
  });

  it("stacks the events lists vertically and keeps the shared wrap grid", () => {
    // The shared well-list rule stays a wrapping flex grid (health
    // and workspaces rely on it); the events screen overrides to a
    // vertical full-width stack, scoped on .events-view so the
    // override cannot leak to other well lists. The stack spacing
    // comes from .interact-card's margin-bottom: the flex gap does
    // not apply to a block container, so no double-spacing.
    const lists = readCss("lists.css");
    const shared = ruleBody(lists, ".container-well .item-list");
    expect(shared).toBeTruthy();
    expect(shared).toContain("display: flex");
    expect(shared).toContain("flex-wrap: wrap");
    expect(shared).toContain("gap: 0.5rem");
    expect(shared).toContain("overflow-y: auto");
    const events = ruleBody(lists, ".events-view .container-well .item-list");
    expect(events).toBeTruthy();
    expect(events).toContain("display: block");
  });

  it("defines .interact-card with the interactable card-row chrome", () => {
    // The clickable card row: light-on-dark chrome resting on a
    // .container-well, hover signalled by the inset accent ring. Like
    // .card-row, the selector out-specifies .item-list li (0,1,1) — a
    // bare class loses the cascade.
    const body = ruleBody(css, ".item-list li.interact-card");
    expect(body).toBeTruthy();
    expect(body).toContain("background: var(--panel)");
    expect(body).toContain("border: 1px solid var(--border)");
    expect(body).toContain("border-radius: 8px");
    expect(body).toContain("padding: 0.6rem 0.75rem");
    expect(body).toContain("margin-bottom: 0.5rem");
    const hover = ruleBody(css, ".item-list li.interact-card:hover");
    expect(hover).toBeTruthy();
    expect(hover).toContain("box-shadow: inset 0 0 0 1px var(--accent)");
  });

  it("defines .focus-outline as the borderless-control focus idiom", () => {
    // Controls without a border have nothing for the .input-field
    // focus treatment to recolour, so they carry a small accent
    // outline instead — centralized here, not scattered per sheet.
    const body = ruleBody(css, ".focus-outline:focus");
    expect(body).toBeTruthy();
    expect(body).toContain("outline");
    expect(body).toContain("var(--accent)");
  });
});

describe("no hardcoded hex literals outside base.css", () => {
  // The palette lives in base.css's :root tokens; every other sheet
  // references them. The remaining legacy literals are the #fff
  // text-on-accent in the form controls and the chat queued badge —
  // the guard FAILS on them so nothing new is ever re-hardcoded, and
  // the exemption list can only shrink.
  const LEGACY_HEX_SHEETS = new Set([
    "forms.css",
    "chat.css",
  ]);

  it("every stylesheet consumes tokens instead of raw hex colours", () => {
    const sheets = fs.readdirSync(CSS_DIR).filter((f) => f.endsWith(".css"));
    // base.css is the palette's home; every other sheet must be clean
    // or listed as pending migration.
    expect(sheets).toContain("base.css");
    expect(sheets).toContain("components.css");
    const offenders = [];
    for (const sheet of sheets) {
      if (sheet === "base.css" || LEGACY_HEX_SHEETS.has(sheet)) continue;
      const css = readCss(sheet);
      // Strip comments: a hex-looking value inside prose (e.g. a
      // comment naming the hover colour) is documentation, not a rule.
      const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
      // Hex colour literals only: 3, 4, 6 or 8 hex digits followed by
      // a non-hex boundary (#fff, #ffffff). Long words after # are not
      // colours; anchor the end so 7+ digit runs never match.
      const hexRe = /#[0-9a-fA-F]{3,8}(?![0-9a-fA-F])/g;
      if (hexRe.test(code)) offenders.push(sheet);
    }
    expect(offenders).toEqual([]);
  });
});

run();