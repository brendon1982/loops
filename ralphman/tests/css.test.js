"use strict";

// Regression tests for the "hidden attribute is ignored" bug.
//
// Commit d24f3e9 replaced the `.hidden { display: none; }` CSS class with
// the native `hidden` attribute, but never added a `[hidden] { display:
// none; }` rule. Because the native `hidden` attribute is overridden by
// any explicit `display` declaration (e.g. `.view { display: grid; }` or
// `.modal-overlay { display: flex; }`), elements marked `hidden` stayed
// visible:
//   - clicking the side menu appeared to do nothing (all views stacked),
//   - the empty delete-confirmation dialog was visible on page load.
//
// The fake DOM in harness.js ignores CSS, so these tests assert on the
// stylesheets themselves plus the assembled HTML.

const { describe, it, expect, run } = require("./harness.js");
const { assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const STATIC_DIR = path.join(__dirname, "..", "static");
const CSS_DIR = path.join(STATIC_DIR, "css");

function readCss(name) {
  return fs.readFileSync(path.join(CSS_DIR, name), "utf-8");
}

// Collects the stylesheets the page actually loads, in load order.
function pageStylesheets() {
  const head = fs.readFileSync(path.join(STATIC_DIR, "partials", "head.html"), "utf-8");
  const hrefs = [];
  const linkRe = /<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/g;
  let m;
  while ((m = linkRe.exec(head)) !== null) hrefs.push(m[1]);
  return hrefs.map((href) => readCss(path.basename(href)));
}

// Finds the body of a simple selector rule, e.g. ruleBody(css, ".view").
function ruleBody(css, selector) {
  const re = new RegExp(
    "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
    "\\s*\\{([^}]*)\\}", "m");
  const m = re.exec(css);
  return m ? m[1] : null;
}

describe("hidden attribute CSS", () => {
  it("defines a [hidden] rule that hides elements with display: none", () => {
    const all = pageStylesheets().join("\n");
    const body = ruleBody(all, "[hidden]");
    expect(body).toBeTruthy();
    expect(body).toContain("display: none");
  });

  it("the [hidden] rule wins over component display rules (!important)", () => {
    // .view { display: grid; } and .modal-overlay { display: flex; } set an
    // explicit display, which would override a plain `[hidden] { display:
    // none; }` rule. The fix must therefore use !important.
    const all = pageStylesheets().join("\n");
    const body = ruleBody(all, "[hidden]");
    expect(body).toBeTruthy();
    expect(body).toContain("!important");
  });

  it("component stylesheets still set explicit display on views", () => {
    // Sanity check: the bug only manifests because these rules exist.
    expect(ruleBody(readCss("layout.css"), ".view")).toContain("display: grid");
  });

  it("the confirm-dialog shadow styles keep the [hidden] !important rule", () => {
    // The modal now lives inside the <confirm-dialog> shadow root; its
    // styles moved from css/modal.css into a <style> block in confirm.js.
    // The overlay sets an explicit display, so the shadow root needs its
    // own `[hidden] { display: none !important; }` rule.
    const js = fs.readFileSync(path.join(STATIC_DIR, "js", "confirm.js"), "utf-8");
    const styleMatch = /<style>([\s\S]*?)<\/style>/.exec(js);
    expect(styleMatch).toBeTruthy();
    const css = styleMatch[1];
    expect(ruleBody(css, "[hidden]")).toContain("display: none !important");
    expect(ruleBody(css, ".modal-overlay")).toContain("display: flex");
  });
});

describe("page load state", () => {
  const html = assembleIndexHtml();

  it("includes the confirm-dialog element in the initial HTML", () => {
    // The overlay markup is created by the element at runtime (inside its
    // shadow root, hidden by default), so the page only needs the tag.
    expect(html).toContain("<confirm-dialog");
  });

  it("marks every view except goals hidden in the initial HTML", () => {
    const viewRe = /<section[^>]*id="([a-z-]+)-view"[^>]*>/g;

    let m;
    let count = 0;
    while ((m = viewRe.exec(html)) !== null) {
      count++;
      const tag = m[0];
      if (m[1] === "goals") {
        expect(tag.includes("hidden")).toBeFalsy();
      } else {
        expect(tag).toContain("hidden");
      }
    }
    expect(count).toBe(8);
  });
});

describe("button cluster styling", () => {
  const html = assembleIndexHtml();

  it("defines a .btn-cluster rule with flex, gap and wrap", () => {
    const body = ruleBody(readCss("layout.css"), ".btn-cluster");
    expect(body).toBeTruthy();
    expect(body).toContain("display: flex");
    expect(body).toContain("gap:");
    expect(body).toContain("flex-wrap: wrap");
  });

  it("applies btn-cluster to the goals editor, board, feeder and settings clusters", () => {
    const clusterRe = /<div[^>]*class="[^"]*btn-cluster[^"]*"[^>]*>/g;
    const matches = html.match(clusterRe) || [];
    // The board view contributes three clusters (header system controls,
    // feature dialog footer, goal dialog footer); the chat view header
    // contributes one (context meter + Delete Chat); the health view
    // header contributes one (verdict badge + Refresh).
    expect(matches.length).toBe(8);
    expect(/<div class="btn-cluster">\s*<input id="goal-name"/.test(html)).toBeTruthy();
    expect(html.includes('<div id="feeder-controls" class="btn-cluster">')).toBeTruthy();
    expect(html.includes('<div id="settings-controls" class="btn-cluster">')).toBeTruthy();
  });
});

describe("item list selection indicator", () => {
  // Regression tests for the clipped selection indicator bug.
  //
  // `.item-list` sets `overflow-y: auto`, making the <ul> a clipping/scroll
  // container. The selected item used `outline: 1px solid var(--accent)`,
  // which paints outside the border box and was clipped on the left/right
  // (items are full-width) and on top/bottom for the first/last items.
  // The fix replaces the outline with an inset box-shadow, which paints
  // inside the border box and can never be clipped. The same applies to
  // the keyboard focus ring on `.item-button:focus-visible`.

  const css = readCss("lists.css");

  it("styles the selected item with an inset box-shadow, not an outline", () => {
    const body = ruleBody(css, ".item-list li.selected");
    expect(body).toBeTruthy();
    expect(body).toContain("box-shadow: inset 0 0 0 1px var(--accent)");
    expect(body.includes("outline")).toBeFalsy();
  });

  it("styles the focus ring with an inset box-shadow, not an outline", () => {
    const body = ruleBody(css, ".item-list li .item-button:focus-visible");
    expect(body).toBeTruthy();
    expect(body).toContain("box-shadow: inset 0 0 0 2px var(--accent)");
    expect(body).toContain("outline: none");
    expect(body.includes("outline-offset")).toBeFalsy();
  });

  it("keeps the .item-list scroll container untouched", () => {
    // The fix must not change list geometry: the scroll container and
    // row paddings stay as they were.
    const body = ruleBody(css, ".item-list");
    expect(body).toBeTruthy();
    expect(body).toContain("overflow-y: auto");
    expect(body).toContain("padding: 0");
    const liBody = ruleBody(css, ".item-list li");
    expect(liBody).toContain("padding: 0.5rem 0.6rem");
  });
});

run();