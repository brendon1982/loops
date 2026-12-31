"use strict";

// The feature dialog's history-row builder: the shared
// buildHistoryRow (board-helpers.js) for the plain status rows plus
// the feature-only ``worktree_created`` rows, whose JSON ``detail``
// (branch + worktree path) renders as a trailing part of the line.
// The goal dialog never renders feature rows and never sees this
// builder — its history output stays the shared builder's shape.
//
// Plain browser script (no modules): loaded after board-helpers.js
// and before board-feature-dialog.js in foot.html / tests/load.js, so
// its top-level function declarations are visible to the feature
// dialog in the shared scope.

// The label for a ``worktree_created`` row: the branch renders as the
// row's detail ("worktree created (feature/<slug>)").
const FEATURE_WORKTREE_LABEL = "worktree created";

// Parse a history row's ``detail`` JSON (the server stores a JSON
// string or NULL); unparseable or absent detail yields null.
function parseHistoryDetail(row) {
  if (!row || !row.detail) return null;
  try {
    const parsed = JSON.parse(row.detail);
    return (parsed && typeof parsed === "object") ? parsed : null;
  } catch (err) {
    return null;
  }
}

// One feature history row: the shared buildHistoryRow for every
// reason except ``worktree_created`` (goal-shaped rows stay
// byte-identical to the goal dialog's); a ``worktree_created`` row
// renders as its own timestamped line —
// ``date — worktree created (feature/<slug>) · <worktree path>`` —
// with the path appended as the trailing detail when present.
// Same keyed contract as the shared builder ({ key, node, update }).
function buildFeatureHistoryRow(row, labels) {
  const isWorktree = row.reason === "worktree_created";
  if (!isWorktree) {
    // The plain row kind: the shared builder's shape, untouched.
    return buildHistoryRow(row, labels);
  }
  const text = textNode("board-history-text", "");
  const div = h("div", { class: "board-history-row" }, text);

  function update(next) {
    const detail = parseHistoryDetail(next) || {};
    const line = metaLine(
      formatDate(next.created) + " \u2014 " + FEATURE_WORKTREE_LABEL
        + (detail.branch ? " (" + detail.branch + ")" : ""),
      detail.worktree_path || "");
    text.textContent = line;
  }

  update(row);
  return { key: row.id, node: div, update };
}