"use strict";

// Tests for the shared Markdown render utility (static/js/markdown.js,
// goal MD-A). renderMarkdown is the only sanctioned path from untrusted
// model/user text to innerHTML: marked parses, DOMPurify sanitizes.
// Pure function — no DOM needed, so no fake DOM is installed.

const { describe, it, expect, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");

describe("markdown.js", () => {
  let ctx;

  function setup() {
    ctx = loadClientModules();
  }

  describe("renderMarkdown() — basics", () => {
    it("renders headings", () => {
      setup();
      expect(ctx.renderMarkdown("# Title")).toContain("<h1>Title</h1>");
      expect(ctx.renderMarkdown("## Sub")).toContain("<h2>Sub</h2>");
    });

    it("renders bold, italic, and inline code", () => {
      setup();
      const html = ctx.renderMarkdown("**bold** *italic* `code`");
      expect(html).toContain("<strong>bold</strong>");
      expect(html).toContain("<em>italic</em>");
      expect(html).toContain("<code>code</code>");
    });

    it("renders fenced code blocks", () => {
      setup();
      const html = ctx.renderMarkdown("```\nlet x = 1;\n```");
      expect(html).toContain("<pre>");
      expect(html).toContain("<code>");
      expect(html).toContain("let x = 1;");
    });

    it("renders unordered lists", () => {
      setup();
      const html = ctx.renderMarkdown("- one\n- two");
      expect(html).toContain("<ul>");
      expect(html).toContain("<li>one</li>");
      expect(html).toContain("<li>two</li>");
    });

    it("renders ordered lists", () => {
      setup();
      const html = ctx.renderMarkdown("1. first\n2. second");
      expect(html).toContain("<ol>");
      expect(html).toContain("<li>first</li>");
      expect(html).toContain("<li>second</li>");
    });
  });

  describe("renderMarkdown() — links and sanitization", () => {
    it("renders ordinary links", () => {
      setup();
      const html = ctx.renderMarkdown("[example](https://example.com)");
      expect(html).toContain("<a href=\"https://example.com\">example</a>");
    });

    it("neutralizes javascript: URL links", () => {
      setup();
      const html = ctx.renderMarkdown("[click](javascript:alert(1))");
      expect(html).not.toContain("javascript:");
      expect(html).toContain("click");
    });

    it("does not let raw <script> survive", () => {
      setup();
      const html = ctx.renderMarkdown("before <script>alert(1)</script> after");
      expect(html).not.toContain("<script");
      expect(html).not.toContain("alert(1)");
      expect(html).toContain("before");
      expect(html).toContain("after");
    });

    it("strips event-handler attributes like onerror", () => {
      setup();
      const html = ctx.renderMarkdown("<img src=x onerror=alert(1)>");
      expect(html).not.toContain("onerror");
      expect(html).not.toContain("alert(1)");
    });
  });

  describe("renderMarkdown() — null safety", () => {
    it("returns an empty string for null", () => {
      setup();
      expect(ctx.renderMarkdown(null)).toBe("");
    });

    it("returns an empty string for undefined", () => {
      setup();
      expect(ctx.renderMarkdown(undefined)).toBe("");
    });

    it("returns an empty string for empty input", () => {
      setup();
      expect(ctx.renderMarkdown("")).toBe("");
    });
  });

  describe("renderMarkdown() — end-to-end", () => {
    it("renders a realistic multi-paragraph model message", () => {
      setup();
      const input = [
        "Here is the summary:",
        "",
        "## Key points",
        "",
        "- The **build** passed",
        "- Tests are *green*",
        "",
        "Run `npm test` to verify, or see the [docs](https://example.com/docs).",
        "",
        "```sh",
        "npm test",
        "```",
      ].join("\n");
      const html = ctx.renderMarkdown(input);
      expect(html).toContain("<h2>Key points</h2>");
      expect(html).toContain("<ul>");
      expect(html).toContain("<strong>build</strong>");
      expect(html).toContain("<em>green</em>");
      expect(html).toContain("<code>npm test</code>");
      expect(html).toContain("<a href=\"https://example.com/docs\">docs</a>");
      expect(html).toContain("<pre>");
      // Paragraph structure: the intro line and the run-line are <p>s.
      expect(html).toContain("<p>Here is the summary:</p>");
      expect(html).toContain("Run <code>npm test</code>");
    });
  });

  run();
});
