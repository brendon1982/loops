"use strict";

// Structural tests for the chat sidebar's chrome: the always-visible
// three-dots row-menu trigger and the full-width archive search input.
// The fake DOM has no layout engine, so like css.test.js these tests
// assert on the stylesheets and the partial sources directly.

const { describe, it, expect, run } = require("./harness.js");
const fs = require("fs");
const path = require("path");

const STATIC_DIR = path.join(__dirname, "..", "static");

function readCss(name) {
  return fs.readFileSync(path.join(STATIC_DIR, "css", name), "utf-8");
}

// Finds the body of a selector rule, e.g. ruleBody(css, ".view").
function ruleBody(css, selector) {
  const re = new RegExp(
    "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
    "\\s*\\{([^}]*)\\}", "m");
  const m = re.exec(css);
  return m ? m[1] : null;
}

describe("chat sidebar: three-dots row trigger (CSS audit)", () => {
  const css = readCss("chat.css");
  const base = ruleBody(css, ".chat-row-menu-button");

  it("is always visible: no hover-reveal opacity rule anywhere", () => {
    // The trigger is visible WITHOUT hovering (an explicit product
    // choice for this sidebar): no opacity:0 reveal pattern may come
    // back on the class, including via li:hover/focus-within.
    expect(css).not.toMatch(/\.chat-row-menu-button[^{}]*\{[^}]*opacity/);
    expect(css).not.toMatch(/li:hover \.chat-row-menu-button/);
    expect(css).not.toMatch(/li:focus-within \.chat-row-menu-button/);
  });

  it("reserves its own space in the row (not floating)", () => {
    expect(base).toBeTruthy();
    // A flex child that keeps its width and never shrinks; unlike the
    // composer's absolutely-positioned attach button, nothing here
    // positions it over the row's text.
    expect(base).toMatch(/flex: 0 0 auto/);
    expect(base).not.toMatch(/position:\s*absolute/);
    expect(base).not.toMatch(/position:\s*fixed/);
  });

  it("is vertically centred in the row", () => {
    // The li row is a two-line flex container with no align-items,
    // so the fixed-height trigger needs explicit centring: align-self
    // centres the box, and auto block margins absorb any remaining
    // slack symmetrically. Without these the icon hugs the row's top.
    expect(base).toMatch(/align-self: center/);
    expect(base).toMatch(/margin-block: auto/);
    // The shared row rule must stay untouched: adding centring there
    // would shift every list row in the app, not just this sidebar.
    const lists = readCss("lists.css");
    const li = ruleBody(lists, ".item-list li");
    expect(li).toBeTruthy();
    expect(li).not.toMatch(/align-items/);
  });

  it("is a plain icon: no button chrome, muted by default", () => {
    expect(base).toMatch(/background: none/);
    expect(base).toMatch(/border: none/);
    expect(base).toMatch(/color: var\(--muted\)/);
    // The global button:hover brightness filter must be neutralized
    // (the .chat-attach-button precedent), resting and hovered.
    expect(base).toMatch(/filter: none/);
    const hover = ruleBody(css, ".chat-row-menu-button:hover");
    expect(hover).toBeTruthy();
    expect(hover).toMatch(/color: var\(--text\)/);
    expect(hover).toMatch(/filter: none/);
  });

  it("renders the vertical-ellipsis glyph from icons.js", () => {
    // The trigger's icon is three dots stacked VERTICALLY: the
    // ellipsis-vertical Heroicon (exists in the vendored sprite), not
    // the horizontal variant.
    const list = fs.readFileSync(
      path.join(STATIC_DIR, "js", "chat-list.js"), "utf-8");
    expect(list).toContain('icon("ellipsis-vertical")');
    expect(list).not.toContain("ellipsis-horizontal");
    const sprite = fs.readFileSync(
      path.join(STATIC_DIR, "svg", "vendor", "heroicons-24-outline.svg"),
      "utf-8");
    expect(sprite).toContain('id="outline-ellipsis-vertical"');
  });
});

describe("chat sidebar: archive search width (CSS audit)", () => {
  const css = readCss("chat.css");

  it("the search input stretches to the panel's full inner width", () => {
    // The shared .input-field owns only the resting box; the
    // sidebar-scoped width rule is what fills the strip. Scoped to
    // the archive search so other views' .input-field stay untouched.
    const width = ruleBody(css, ".chat-archive-search input");
    expect(width).toBeTruthy();
    expect(width).toMatch(/width: 100%/);
  });

  it("the search strip separates itself from the list below", () => {
    // Uniform padding on every side: a zero bottom padding left the
    // first list row flush against the input.
    const strip = ruleBody(css, ".chat-archive-search");
    expect(strip).toBeTruthy();
    expect(strip).toMatch(/padding: 8px/);
    expect(strip).not.toMatch(/padding:[^;]*\b0\b/);
  });

  it("the partial keeps the search input inside #chat-archive-search", () => {
    const html = fs.readFileSync(
      path.join(STATIC_DIR, "partials", "view-chat.html"), "utf-8");
    const m = html.match(
      /<div id="chat-archive-search" class="chat-archive-search" hidden>([\s\S]*?)<\/div>/);
    expect(m).toBeTruthy();
    expect(m[1]).toContain('id="chat-archive-search-input"');
    expect(m[1]).toContain("input-field");
  });
});

run();
