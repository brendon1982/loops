"use strict";

const { describe, it, expect, run } = require("./harness.js");

describe("Board view: goal dialog (stylesheet contract)", () => {
it("the comment textarea resizes vertically only and the plus button tracks the box", () => {
  // The fake DOM has no layout engine, so assert the stylesheet
  // contract directly (the same approach as the CSS assertions in
  // board-feature-dialog.test.js).
  const fs = require("fs");
  const path = require("path");
  // Comment-box rules live in board-dialogs.css after the board split.
  const css = fs.readFileSync(
    path.join(__dirname, "..", "static", "css", "board-dialogs.css"), "utf-8");
  const ruleBody = (selector) => {
    const re = new RegExp(
      "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
      "\\s*\\{([^}]*)\\}", "m");
    const m = re.exec(css);
    return m ? m[1] : null;
  };
  // Vertical resize only: a horizontal drag would collide with the
  // floating plus button anchored over the textarea's right edge.
  const textarea = ruleBody(".board-goal-comment-box textarea");
  expect(textarea).toBeTruthy();
  expect(textarea).toContain("resize: vertical");
  // The plus button anchors to the box container (position: relative)
  // and centers on its height, so it tracks a vertical resize of the
  // textarea inside the box.
  const box = ruleBody(".board-goal-comment-box");
  expect(box).toBeTruthy();
  expect(box).toContain("position: relative");
  const submit = ruleBody(".board-goal-comment-submit");
  expect(submit).toBeTruthy();
  expect(submit).toContain("position: absolute");
  expect(submit).toContain("top: 50%");
});

});

run();
