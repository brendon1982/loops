"use strict";

// Stylesheet contract for the Prompts screen's Structure-tab badges
// (the provenance and condition markers in the row head). The fake
// DOM has no layout engine, so this asserts the stylesheet rules
// directly (same approach as board-goal-css.test.js).

const { describe, it, expect, run } = require("./harness.js");
const fs = require("fs");
const path = require("path");

describe("Prompts screen: Structure badge (stylesheet contract)", () => {
  const css = fs.readFileSync(
    path.join(__dirname, "..", "static", "css", "prompts.css"), "utf-8");

  it("the row head's meta line lets the badges use the full row width", () => {
    const ruleBody = (selector) => {
      const re = new RegExp(
        "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
        "\\s*\\{([^}]*)\\}", "m");
      const m = re.exec(css);
      return m ? m[1] : null;
    };
    // The meta line wraps its children and carries no width constraint
    // of its own, so a badge may grow to the row's full width.
    const meta = ruleBody(".prompts-section-meta");
    expect(meta).toBeTruthy();
    expect(meta).toContain("flex-wrap: wrap");
    expect(meta).not.toContain("max-width");
    // The badges themselves are unconstrained: a long label (a full
    // condition phrase, a truncated provenance string) wraps inside
    // the pill instead of being forced onto one unbreakable nowrap
    // line.
    const badge = ruleBody(".prompts-badge");
    expect(badge).toBeTruthy();
    expect(badge).toContain("white-space: normal");
    expect(badge).not.toContain("nowrap");
    expect(badge).toContain("overflow-wrap: break-word");
    // The pill radius is capped (1em) so a multi-line badge stays a
    // readable rounded box; the badge look is otherwise unchanged
    // (border, padding, font size).
    expect(badge).toContain("border-radius: 1em");
    expect(badge).toContain("border: 1px solid var(--border)");
    expect(badge).toContain("padding: 0 0.45rem");
    expect(badge).toContain("font-size: 0.78em");
    // The condition met/unmet colors survive the unconstrained shape.
    const met = ruleBody(".prompts-condition-met");
    expect(met).toBeTruthy();
    expect(met).toContain("color: var(--ok)");
    const unmet = ruleBody(".prompts-condition-unmet");
    expect(unmet).toBeTruthy();
    expect(unmet).toContain("color: var(--warn)");
  });
});

run();