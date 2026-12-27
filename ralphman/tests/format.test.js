"use strict";

// Tests for the shared formatting helpers (static/js/format.js).
// Pure functions only — no DOM needed, so no fake DOM is installed.

const { describe, it, expect, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");

describe("format.js", () => {
  let ctx;

  function setup() {
    ctx = loadClientModules();
  }

  describe("formatTokens()", () => {
    it("passes counts below 1000 through unchanged", () => {
      setup();
      expect(ctx.formatTokens(0)).toBe("0");
      expect(ctx.formatTokens(1)).toBe("1");
      expect(ctx.formatTokens(999)).toBe("999");
    });

    it("compacts thousands with one decimal", () => {
      setup();
      expect(ctx.formatTokens(1000)).toBe("1k");
      expect(ctx.formatTokens(1234)).toBe("1.2k");
      expect(ctx.formatTokens(1250)).toBe("1.3k");
      expect(ctx.formatTokens(9999)).toBe("10k");
    });

    it("drops the decimal at 100k and above", () => {
      setup();
      expect(ctx.formatTokens(128000)).toBe("128k");
      expect(ctx.formatTokens(1234567)).toBe("1235k");
    });
  });

  describe("formatDurationSeconds()", () => {
    it("formats sub-minute durations as seconds", () => {
      setup();
      expect(ctx.formatDurationSeconds(0)).toBe("0s");
      expect(ctx.formatDurationSeconds(12)).toBe("12s");
      expect(ctx.formatDurationSeconds(59)).toBe("59s");
    });

    it("formats minutes and seconds", () => {
      setup();
      expect(ctx.formatDurationSeconds(60)).toBe("1m 0s");
      expect(ctx.formatDurationSeconds(65)).toBe("1m 5s");
      expect(ctx.formatDurationSeconds(3599)).toBe("59m 59s");
    });

    it("formats hours and minutes past an hour", () => {
      setup();
      expect(ctx.formatDurationSeconds(3600)).toBe("1h 0m");
      expect(ctx.formatDurationSeconds(7500)).toBe("2h 5m");
    });

    it("rounds fractional seconds", () => {
      setup();
      expect(ctx.formatDurationSeconds(12.4)).toBe("12s");
      expect(ctx.formatDurationSeconds(12.6)).toBe("13s");
    });
  });

  describe("formatDate()", () => {
    it("returns an empty string for falsy epochs", () => {
      setup();
      expect(ctx.formatDate(0)).toBe("");
      expect(ctx.formatDate(null)).toBe("");
      expect(ctx.formatDate(undefined)).toBe("");
    });

    it("formats an epoch in seconds as date + time", () => {
      setup();
      // No config injected: the accessors fall back to the default.
      const epoch = 1700000000;
      const date = new Date(epoch * 1000);
      expect(ctx.formatDate(epoch))
        .toBe(date.toLocaleDateString() + " " + date.toLocaleTimeString());
    });

    it("falls back to the browser locale for an unknown setting", () => {
      setup();
      ctx.setAppConfig(ctx.appConfigFromSettings({ dateFormat: "nonsense" }));
      const epoch = 1700000000;
      const date = new Date(epoch * 1000);
      expect(ctx.formatDate(epoch))
        .toBe(date.toLocaleDateString() + " " + date.toLocaleTimeString());
    });

    it("renders a fixed UTC string with the iso setting", () => {
      setup();
      ctx.setAppConfig({ dateFormat: "iso" });
      // 2023-11-14T22:13:20Z in epoch seconds.
      expect(ctx.formatDate(1700000000)).toBe("2023-11-14 22:13:20");
    });

    it("renders seconds precision under the iso setting", () => {
      setup();
      ctx.setAppConfig({ dateFormat: "iso" });
      expect(ctx.formatDate(1)).toBe("1970-01-01 00:00:01");
    });
  });

  describe("truncate()", () => {
    it("leaves short text untouched", () => {
      setup();
      expect(ctx.truncate("hello", 10)).toBe("hello");
      expect(ctx.truncate("hello", 5)).toBe("hello");
    });

    it("cuts long text with an ellipsis", () => {
      setup();
      expect(ctx.truncate("hello world", 6)).toBe("hello\u2026");
    });

    it("collapses whitespace before measuring", () => {
      setup();
      expect(ctx.truncate("  a  b\n c ", 10)).toBe("a b c");
    });

    it("is null-safe", () => {
      setup();
      expect(ctx.truncate(null, 10)).toBe("");
      expect(ctx.truncate(undefined, 10)).toBe("");
      expect(ctx.truncate("", 10)).toBe("");
    });
  });

  describe("metaLine()", () => {
    it("joins parts with a middle dot", () => {
      setup();
      expect(ctx.metaLine("a", "b", "c")).toBe("a \u00b7 b \u00b7 c");
      expect(ctx.metaLine("only")).toBe("only");
    });

    it("skips empty and nullish parts", () => {
      setup();
      expect(ctx.metaLine("a", "", "b")).toBe("a \u00b7 b");
      expect(ctx.metaLine("", null, "b")).toBe("b");
      expect(ctx.metaLine("", "")).toBe("");
    });
  });
});

run();