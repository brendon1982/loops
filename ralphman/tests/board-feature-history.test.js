"use strict";

// The feature dialog's History tab: the history rows the dialog
// renders from /api/board/features/<id>/history — the plain status
// rows AND the ``worktree_created`` rows (the shared REASON_LABELS
// label plus the row's JSON detail: branch and worktree path).
// Extracted from board-feature-dialog.test.js (cohesion: the history
// tab's rendering scenarios live together; the shared boot harness
// and helpers are the same modules the feature-dialog tests use).

const { describe, it, expect, flush, run } = require("./harness.js");
const helpers = require("./board-feature-dialog-test-helpers.js");
const { feature, FEATURES, SYSTEM_STOPPED, calls, featureDiv } = helpers;

// Per-boot handles; setup() captures them so the test bodies keep the
// exact names from the monolith (the same capture pattern as the
// goal-dialog test modules).
let dom, ctx, board, confirmDialog, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    helpers.setup(routes));
}

// The worktree_created row shape the server produces: the detail is a
// JSON string carrying the branch and the worktree path.
const WORKTREE_ROW = {
  id: 3, card_id: "f1", from_column: "running", to_column: "running",
  reason: "worktree_created", exit_status: null, error: null,
  created: 300,
  detail: JSON.stringify({ branch: "feature/login-flow",
    worktree_path: "C:/wt/feature/login-flow" }),
};

// Boot the dialog with f1's history extended by ``rows``.
function setupWithHistory(rows) {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1",
      body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: rows } },
  ]);
}

// Open the dialog and switch to the history tab; resolves after the
// rows have rendered.
async function openHistoryTab() {
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("feature-tab-history").click();
  await flush();
}

describe("feature dialog history: worktree_created rows", () => {
  it("renders a worktree_created row with its label and branch detail", async () => {
    setupWithHistory(helpers.FEATURE_HISTORY.concat([WORKTREE_ROW]));
    await openHistoryTab();
    const rows = dom.getElementById("feature-history").children;
    expect(rows).toHaveLength(3);
    expect(rows[2].textContent).toContain("worktree created");
    expect(rows[2].textContent).toContain("feature/login-flow");
  });

  it("appends the worktree path as the trailing detail", async () => {
    setupWithHistory(helpers.FEATURE_HISTORY.concat([WORKTREE_ROW]));
    await openHistoryTab();
    const rows = dom.getElementById("feature-history").children;
    expect(rows[2].textContent).toContain("C:/wt/feature/login-flow");
  });

  it("renders a row without a detail like the plain rows", async () => {
    // A worktree_created row whose detail is absent (older rows or a
    // writer without one) keeps the label; nothing else renders.
    setupWithHistory(helpers.FEATURE_HISTORY.concat([
      Object.assign({}, WORKTREE_ROW, { detail: null }),
    ]));
    await openHistoryTab();
    const rows = dom.getElementById("feature-history").children;
    expect(rows).toHaveLength(3);
    expect(rows[2].textContent).toContain("worktree created");
    expect(rows[2].textContent).not.toContain("null");
  });

  it("multiple creation episodes render as multiple rows", async () => {
    setupWithHistory(helpers.FEATURE_HISTORY.concat([
      WORKTREE_ROW,
      Object.assign({}, WORKTREE_ROW, { id: 4, created: 400,
        detail: JSON.stringify({ branch: "feature/login-flow",
          worktree_path: "C:/wt/two" }) }),
    ]));
    await openHistoryTab();
    const rows = dom.getElementById("feature-history").children;
    expect(rows).toHaveLength(4);
    expect(rows[2].textContent).toContain("worktree created");
    expect(rows[3].textContent).toContain("worktree created");
    expect(rows[3].textContent).toContain("C:/wt/two");
  });

  it("status rows still render through the shared row shape", async () => {
    setupWithHistory(helpers.FEATURE_HISTORY.concat([WORKTREE_ROW]));
    await openHistoryTab();
    const rows = dom.getElementById("feature-history").children;
    // The plain status rows keep the date — from → to (reason) shape.
    expect(rows[0].textContent).toContain("created");
    expect(rows[1].textContent).toContain("Draft");
    expect(rows[1].textContent).toContain("Running");
    expect(rows[1].textContent).toContain("→");
  });
});

run();