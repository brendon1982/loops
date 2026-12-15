"use strict";

// Tests for the shared helpers in static/js/tool-bubble.js. The
// <tool-bubble> element itself is exercised through the chat/runs view
// tests; this file covers the pure shared formatters, starting with
// parseUsage (goal H3).

const { describe, it, expect, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");

describe("tool-bubble.js", () => {
  let ctx;

  function setup() {
    ctx = loadClientModules();
  }

  describe("parseUsage()", () => {
    it("parses a valid usage dict", () => {
      setup();
      const usage = ctx.parseUsage({
        prompt_tokens: 12400,
        completion_tokens: 512,
      });
      expect(usage.prompt).toBe(12400);
      expect(usage.completion).toBe(512);
      expect(usage.cached).toBe(0);
    });

    it("reads cached tokens from prompt_tokens_details", () => {
      setup();
      const usage = ctx.parseUsage({
        prompt_tokens: 5800,
        completion_tokens: 67,
        prompt_tokens_details: { cached_tokens: 4096 },
      });
      expect(usage.prompt).toBe(5800);
      expect(usage.completion).toBe(67);
      expect(usage.cached).toBe(4096);
    });

    it("defaults cached to 0 when the details block is absent", () => {
      setup();
      const usage = ctx.parseUsage({ prompt_tokens: 10, completion_tokens: 2 });
      expect(usage.cached).toBe(0);
    });

    it("coerces numeric strings to numbers", () => {
      setup();
      const usage = ctx.parseUsage({
        prompt_tokens: "100",
        completion_tokens: "20",
      });
      expect(usage.prompt).toBe(100);
      expect(usage.completion).toBe(20);
      expect(usage.cached).toBe(0);
    });

    it("returns null when prompt_tokens is missing", () => {
      setup();
      expect(ctx.parseUsage({ completion_tokens: 5 })).toBeNull();
    });

    it("returns null when completion_tokens is missing", () => {
      setup();
      expect(ctx.parseUsage({ prompt_tokens: 5 })).toBeNull();
    });

    it("returns null for non-numeric counts", () => {
      setup();
      expect(ctx.parseUsage({
        prompt_tokens: "lots",
        completion_tokens: null,
      })).toBeNull();
      expect(ctx.parseUsage({
        prompt_tokens: undefined,
        completion_tokens: 3,
      })).toBeNull();
    });

    it("returns null for negative counts", () => {
      setup();
      expect(ctx.parseUsage({
        prompt_tokens: -1,
        completion_tokens: 3,
      })).toBeNull();
    });

    it("returns null for null/undefined/non-object input", () => {
      setup();
      expect(ctx.parseUsage(null)).toBeNull();
      expect(ctx.parseUsage(undefined)).toBeNull();
      expect(ctx.parseUsage("usage")).toBeNull();
      expect(ctx.parseUsage(42)).toBeNull();
    });
  });

  describe("formatUsageText()", () => {
    it("formats prompt and completion compactly", () => {
      setup();
      const text = ctx.formatUsageText({
        prompt: 12400, completion: 512, cached: 0,
      });
      expect(text).toBe("12.4k in / 512 out");
    });

    it("appends the cached suffix when cached is positive", () => {
      setup();
      const text = ctx.formatUsageText({
        prompt: 5800, completion: 67, cached: 4096,
      });
      expect(text).toBe("5.8k in / 67 out \u00b7 4.1k cached");
    });

    it("omits the cached suffix when cached is zero", () => {
      setup();
      const text = ctx.formatUsageText({
        prompt: 1200, completion: 34, cached: 0,
      });
      expect(text).toBe("1.2k in / 34 out");
      expect(text).not.toContain("cached");
    });
  });

  describe("usageTooltip()", () => {
    it("reports the exact raw counts", () => {
      setup();
      const tip = ctx.usageTooltip({
        prompt: 5800, completion: 67, cached: 4096,
      });
      expect(tip).toContain("prompt: 5800");
      expect(tip).toContain("completion: 67");
      expect(tip).toContain("cached: 4096");
    });

    it("reports zero cached when none", () => {
      setup();
      const tip = ctx.usageTooltip({
        prompt: 10, completion: 2, cached: 0,
      });
      expect(tip).toContain("cached: 0");
    });
  });
});

run();
