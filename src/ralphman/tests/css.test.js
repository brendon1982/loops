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

describe("log-event spacing rhythm", () => {
  // The shared log-event family (runs.css + log-renderer.js) inverts
  // the old uniform spacing: bubbles within one step group stay tight,
  // the clear separation sits between groups. Grouping is structural:
  // the renderer wraps nodes in `log-event-group` only when the step
  // key changes, so plain sibling selectors decide the rhythm on
  // every surface (the fake DOM ignores CSS — assert on rules).

  const runs = readCss("runs.css");
  // The board partials were split out of board.css; the events
  // thread (board-events.css) and the attention block (board-cards.css)
  // must be searched, so concatenate them into one "board" stylesheet.
  const board = readCss("board-events.css") + "\n" + readCss("board-cards.css");

  it("gives a group boundary the clear separation", () => {
    // A wrapper sibling is always a new group (the renderer wraps only
    // on group change): `X + wrapper` is the boundary pattern.
    // ruleBody matches the selector immediately before the brace: the
    // LAST member of the grouped rule (its earlier members share the body).
    const boundary = ruleBody(runs, ".log-event + .log-event-group");
    expect(boundary).toBeTruthy();
    expect(boundary).toContain("margin-top: 0.5rem");
  });

  it("keeps same-group siblings tight, overriding the boundary rule", () => {
    // Bare adjacency after a boundary wrapper: a bare node only
    // follows a wrapper when it continues the SAME step (a new step
    // would have gotten its own wrapper), so the data-group check
    // pins the intent. Both rules carry 3px.
    // Bare-bare continuation, a continuation after its group's
    // wrapper, and inside-wrapper siblings share the tight rule; the
    // first two members are covered by the last member's body.
    const tight = ruleBody(runs,
      ".log-event-group > .log-event + .log-event");
    expect(tight).toBeTruthy();
    expect(tight).toContain("margin-top: 3px");
  });

  it("stops wrapper children leaking margins through the wrapper", () => {
    // A node inside a wrapper must not collapse its blanket bottom
    // margin onto the wrapper's bottom, or every gap below the group
    // inflates by the family's 0.5rem.
    const body = ruleBody(runs, ".log-event-group > .log-event");
    expect(body).toBeTruthy();
    expect(body).toContain("margin-bottom: 0");
  });

  it("neutralizes the blanket bottom margin inside flex-gap containers", () => {
    // The rhythm is driven from each node's top margin; a trailing
    // 0.5rem would double every gap inside containers that also set a
    // flex gap (the goal dialog's events thread, the Logs view's list).
    // ruleBody queries the last member of the grouped rule; the earlier
    // members (.board-events > .log-event,
    // .board-events > .log-event-group) share its body.
    const body = ruleBody(runs, ".board-events > .log-event-group");
    expect(body).toBeTruthy();
    expect(body).toContain("margin-bottom: 0");
    const listBody = ruleBody(runs, ".event-list > .log-event-group");
    expect(listBody).toBeTruthy();
    expect(listBody).toContain("margin-bottom: 0");
  });

  it("keeps call bubbles tight to the model message that owns them", () => {
    const nested = ruleBody(runs, ".log-event .log-event-collapsible");
    expect(nested).toBeTruthy();
    expect(nested).toContain("margin-bottom: 0");
  });

  it("containers use a tight base gap so the family rhythm survives", () => {
    // A large flex gap would flatten the rhythm into uniformity on
    // every surface: the goal dialog's events thread and the feature
    // dialog's attention block both sit at a tight base gap.
    for (const selector of [".board-events", ".board-attention"]) {
      const body = ruleBody(board, selector);
      expect(body).toBeTruthy();
      expect(body).toMatch(/gap: [0-4]px/);
    }
  });
});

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

  it("marks every view except chat hidden in the initial HTML", () => {
    const viewRe = /<section[^>]*id="([a-z-]+)-view"[^>]*>/g;

    let m;
    let count = 0;
    while ((m = viewRe.exec(html)) !== null) {
      count++;
      const tag = m[0];
      if (m[1] === "chat") {
        expect(tag.includes("hidden")).toBeFalsy();
      } else {
        expect(tag).toContain("hidden");
      }
    }
    // Seven views: the workspaces switcher view is control-plane-only
    // and no longer ships in the workspace UI's index HTML.
    expect(count).toBe(7);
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

  it("applies btn-cluster to the board, chat and settings clusters", () => {
    const clusterRe = /<div[^>]*class="[^"]*btn-cluster[^"]*"[^>]*>/g;
    const matches = html.match(clusterRe) || [];
    // The board view contributes three clusters (header system controls,
    // feature dialog header, goal dialog header); the chat view
    // contributes three (the chat-list header's Do Later toggle +
    // archive toggle + New Chat, the chat thread header's context meter + subagents +
    // Delete Chat, and the subagents dialog header); the health view header
    // contributes one (verdict badge + Refresh); the prompts view
    // header contributes one (generated-at meta + Refresh). The
    // workspaces view's two clusters are control-plane-only and no
    // longer ship in the workspace UI's index HTML.
    expect(matches.length).toBe(9);
    expect(html.includes('<div id="settings-controls" class="btn-cluster">')).toBeTruthy();
  });
});

describe("shared icon-button treatment", () => {
  // Every icon-only button in the app renders at one shared size:
  // a fixed square with the glyph centered. The class contract is
  // forms.css's; each view's partial must put the class on its
  // icon-only buttons so the treatment applies everywhere.

  it("forms.css gives button.icon-only a fixed square size", () => {
    const body = ruleBody(readCss("forms.css"), "button.icon-only");
    expect(body).toBeTruthy();
    expect(body).toContain("display: inline-flex");
    expect(body).toContain("justify-content: center");
    expect(body).toMatch(/width: ([0-9.]+)rem/);
    expect(body).toMatch(/height: ([0-9.]+)rem/);
    // The square must be equal on both axes (one width/height pair).
    const width = /width: ([0-9.]+)rem/.exec(body)[1];
    const height = /height: ([0-9.]+)rem/.exec(body)[1];
    expect(height).toBe(width);
    expect(body).toContain("padding: 0");
  });

  it("icon-only buttons never receive the global brightness hover", () => {
    // The icon-hover rule (docs/css-components.md): an icon button
    // never gets the grey-out/brightness hover on the icon itself —
    // the accent/danger surface is the affordance. The global
    // button:hover brightness is neutralized once, for every
    // .icon-only button, in forms.css.
    const forms = readCss("forms.css");
    expect(forms).toContain("button:hover { filter: brightness(1.1); }");
    const hover = ruleBody(forms, "button.icon-only:hover");
    expect(hover).toBeTruthy();
    expect(hover).toContain("filter: none");
  });

  it("the chrome-less icon contract keeps colour lightening and filter off", () => {
    // A chrome-less icon (no button chrome) is the one that gets a
    // hover effect: muted at rest lightening to --text, with the
    // global brightness filter neutralized at rest AND hover. The
    // chat-row three-dots button is the reference contract.
    const chat = readCss("chat.css");
    const rest = ruleBody(chat, ".chat-row-menu-button");
    expect(rest).toBeTruthy();
    expect(rest).toContain("background: none");
    expect(rest).toContain("border: none");
    expect(rest).toContain("color: var(--muted)");
    expect(rest).toContain("filter: none");
    const hover = ruleBody(chat, ".chat-row-menu-button:hover");
    expect(hover).toBeTruthy();
    expect(hover).toContain("color: var(--text)");
    expect(hover).toContain("filter: none");
  });

  it("every board view button that is icon-only carries the class", () => {
    const html = assembleIndexHtml();
    const boardPartial = fs.readFileSync(
      path.join(STATIC_DIR, "partials", "view-board.html"), "utf-8");
    const buttonRe = /<button[^>]*>/g;
    const buttons = boardPartial.match(buttonRe) || [];
    let iconButtons = 0;
    for (const tag of buttons) {
      const idMatch = /id="([^"]+)"/.exec(tag);
      const cls = (/class="([^"]*)"/.exec(tag) || [])[1] || "";
      const classes = cls.split(/\s+/);
      // Board text buttons (tabs, Save) opt out; every OTHER button in
      // the partial is an icon button and must carry icon-only.
      if (classes.includes("tab") || idMatch[1].includes("save")) {
        expect(classes.includes("icon-only")).toBeFalsy();
        continue;
      }
      iconButtons++;
      expect(classes.includes("icon-only")).toBe(true);
    }
    expect(iconButtons > 0).toBe(true);
    // Sanity: the assembled page sees the same partial.
    expect(html).toContain("btn-feature-close");
  });

  it("the board close buttons are not danger-styled (dismiss, not delete)", () => {
    const boardPartial = fs.readFileSync(
      path.join(STATIC_DIR, "partials", "view-board.html"), "utf-8");
    for (const id of ["btn-feature-close", "btn-goal-close"]) {
      const tagRe = new RegExp("<button[^>]*id=\"" + id + "\"[^>]*>", "g");
      const tag = (boardPartial.match(tagRe) || [""])[0];
      expect(tag).toBeTruthy();
      expect(tag.includes("danger")).toBeFalsy();
      expect(tag.includes("icon-only")).toBeTruthy();
    }
  });

  it("the edit buttons are icon-only pencil toggles, not text buttons", () => {
    const boardPartial = fs.readFileSync(
      path.join(STATIC_DIR, "partials", "view-board.html"), "utf-8");
    for (const [id, label] of [["btn-feature-edit", "feature"],
                               ["btn-goal-edit", "goal"]]) {
      const tagRe = new RegExp("<button[^>]*id=\"" + id + "\"[^>]*>", "g");
      const tag = (boardPartial.match(tagRe) || [""])[0];
      expect(tag).toBeTruthy();
      expect(tag.includes("icon-only")).toBeTruthy();
      expect(tag.toLowerCase()).toContain("edit this " + label);
    }
    // The partial holds no text content: board.js paints the pencil
    // icon and the dialogs own the toggling label.
    expect(/<button id="btn-feature-edit"[^>]*>[^<\s]/.test(boardPartial))
      .toBeFalsy();
    expect(/<button id="btn-goal-edit"[^>]*>[^<\s]/.test(boardPartial))
      .toBeFalsy();
  });

  it("the destructive board buttons keep the danger styling", () => {
    const boardPartial = fs.readFileSync(
      path.join(STATIC_DIR, "partials", "view-board.html"), "utf-8");
    for (const id of ["btn-system-stop", "btn-feature-stop", "btn-goal-stop"]) {
      const tagRe = new RegExp("<button[^>]*id=\"" + id + "\"[^>]*>", "g");
      const tag = (boardPartial.match(tagRe) || [""])[0];
      expect(tag).toBeTruthy();
      expect(tag.includes("danger")).toBeTruthy();
    }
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

describe("explanation readout spacing", () => {
  // The ephemeral readout cards (chat-message-explanation.js in chat,
  // log-explain.js in the log views) seat as the next sibling of the
  // explained bubble — inside the wrapper in the chat view, inside the
  // model-message node in the log views. Neither surface's container
  // gap reaches between those siblings, so each card carries its own
  // top margin: the chat readout matches the transcript's 10px gap,
  // the log readout matches the rhythm's group-boundary value.

  it("separates the chat readout from its bubble with the transcript gap", () => {
    const chat = readCss("chat.css");
    const nested = ruleBody(chat, ".chat-message-assistant .chat-message-explanation");
    expect(nested).toBeTruthy();
    expect(nested).toContain("margin-top: 10px");
    // The margin must stay off the card itself: the placeholder and
    // the readout share the seat and are briefly both in the tree.
    const card = ruleBody(chat, ".chat-message-explanation");
    expect(card).toBeTruthy();
    expect(card.includes("margin-top")).toBeFalsy();
  });

  it("separates the log readout from the explained bubble", () => {
    // The card carries no data-group, so no rhythm adjacency rule
    // matches it; without an explicit margin it sits flush.
    const runs = readCss("runs.css");
    const body = ruleBody(runs, ".log-event-explanation");
    expect(body).toBeTruthy();
    expect(body).toContain("margin-top: 0.5rem");
  });
});

run();
