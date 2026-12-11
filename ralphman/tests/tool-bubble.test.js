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
});

run();
