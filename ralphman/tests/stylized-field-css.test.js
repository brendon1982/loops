"use strict";

// Wiring tests for the <stylized-field> component's shipped assets: the
// page assemblies load its sheet after components.css and its script,
// and the sheet's rules own the modified marker and the error state
// with palette tokens only. The element's behaviour lives in
// stylized-field.test.js (structure, baseline tracking) and
// stylized-field-error.test.js (the error state).

const { describe, it, expect, run } = require("./harness.js");
const { readStatic } = require("./stylized-field-test-helpers.js");

describe("stylized-field.css wiring", () => {
  it("both page assemblies load the sheet after components.css", () => {
    const linkRe = /<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/g;
    for (const partial of ["head.html", "control_head.html"]) {
      const html = readStatic("partials/" + partial);
      const hrefs = [];
      let m;
      while ((m = linkRe.exec(html)) !== null) hrefs.push(m[1]);
      const idx = hrefs.indexOf("css/stylized-field.css");
      // The sheet is present, and components.css sits right before it.
      expect(idx !== -1).toBeTruthy();
      expect(hrefs[idx - 1]).toBe("css/components.css");
    }
  });

  it("both script lists load stylized-field.js", () => {
    const scriptRe = /<script src="([^"]+)"><\/script>/g;
    for (const partial of ["foot.html", "control_foot.html"]) {
      const html = readStatic("partials/" + partial);
      const srcs = [];
      let m;
      while ((m = scriptRe.exec(html)) !== null) srcs.push(m[1]);
      expect(srcs).toContain("js/stylized-field.js");
    }
  });

  it("the marker rules mirror the in-place form effect with tokens", () => {
    const css = readStatic("css/stylized-field.css");
    expect(css).toContain("stylized-field.modified::part(control)");
    expect(css).toContain("outline: 1px solid var(--warn)");
    expect(css).toContain("outline-offset: 1px");
    expect(css).toContain('content: " \\2022 modified"');
    expect(css).toContain("stylized-field.modified::part(hint)::after");
  });

  it("paints the invalid control in the danger token", () => {
    const css = readStatic("css/stylized-field.css");
    expect(css).toContain("stylized-field.invalid::part(control)");
    expect(css).toContain("outline: 1px solid var(--danger)");
  });

  it("puts the invalid rules after the marker rules, at equal specificity", () => {
    // The precedence rule is carried by source order: the invalid
    // rules must come later in the sheet than the marker rules they
    // outrank (equal specificity on the control outline), and must
    // switch off the marker's hint suffix while invalid.
    const css = readStatic("css/stylized-field.css");
    const markerRule = css.indexOf("stylized-field.modified::part(control)");
    const markerSuffix = css.indexOf(
      "stylized-field.modified::part(hint)::after");
    const invalidRule = css.indexOf("stylized-field.invalid::part(control)");
    const invalidSuffix = css.indexOf("stylized-field.invalid::part(hint)::after");
    expect(markerRule >= 0).toBeTruthy();
    expect(markerSuffix >= 0).toBeTruthy();
    expect(invalidRule > markerRule).toBeTruthy();
    expect(invalidSuffix > markerSuffix).toBeTruthy();
    // The suffix is suppressed while invalid, and the outline rule is
    // restated for the both-classes case (invalid outranks modified at
    // equal specificity by order alone). Matched with a newline-agnostic
    // pattern: the sheet's line endings are platform-dependent.
    expect(/stylized-field\.invalid::part\(hint\)::after\s*\{\s*content:\s*none;/.test(css)).toBeTruthy();
    expect(css).toContain(
      "stylized-field.invalid.modified::part(control)");
  });
});

run();
