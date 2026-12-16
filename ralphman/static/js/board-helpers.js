"use strict";

// Shared helpers for board.js: small pure functions and DOM
// builders used by both the feature dialog's pipeline section and the
// goal dialog. Plain browser script (no modules): loaded before board.js
// in foot.html / tests/load.js, so its top-level function declarations
// are visible to board.js in the shared scope.
//
// Canonical log-event rendering (buildLogEventNode and the note-text
// mapping) lives in log-renderer.js — the shared renderer behind the
// Logs view and the board dialogs alike. The board feeds it canonical
// events and its per-seq expansion Set through the deps contract.

// truncate and formatDate live in format.js; setMessage, isAtBottom,
// scrollBottom, textNode, renderEmpty, makeToggle, setHidden,
// createSeqTracker and loadGuarded live in dom.js (loaded before this
// file).

// History-row reason labels (card_history.reason), shared by both
// dialogs' history tabs via buildHistoryRow.
const REASON_LABELS = {
  create: "created", user: "moved by user", scheduler: "scheduler",
  recovery: "recovery", stop: "stopped", status: "status change",
};

// Goal columns, in board order (mirrors board.COLUMNS). Shared by
// board.js (the nested goal lists and the goal summary), the goal
// dialog (history labels) and the feature dialog (goal rows).
const GOAL_COLUMN_LABELS = {
  backlog: "backlog", todo: "todo", wip: "wip",
  done: "done", failed: "failed",
};

// The card title fallback used everywhere a title is rendered.
function displayName(x) {
  return x.title || "(untitled)";
}

// Tab switching: toggle `.active` on the tab buttons and `hidden` on
// the panels for the selected tab, then run the tab-specific side
// effects via `onSelect(tab)`. `tabs` maps tab name -> { button,
// panel }.
function wireTabs({ tabs, onSelect }) {
  return function setTab(tab) {
    for (const name of Object.keys(tabs)) {
      const entry = tabs[name];
      entry.button.classList.toggle("active", name === tab);
      setHidden(entry.panel, name !== tab);
    }
    if (onSelect) onSelect(tab);
  };
}

// One nested goal row: title, column state, failed indicator. Built
// once per goal id; later renders call `update` to mutate it in place
// (the renderList keyed contract in dom.js). `options` carries the
// view-specific extras:
//   onRowClick(goalId) — row click handler (board.js opens the goal
//     dialog; the feature dialog's rows carry buttons instead).
//   onOpen(goalId) / onMove(goalId) — the Open/Move buttons (feature
//     dialog only).
//   canMove(column) — the Move button's visibility rule.
function buildGoalRow(goal, options) {
  const opts = options || {};
  const title = h("span", { class: "board-goal-title" });
  const column = h("span", { class: "board-goal-column" });
  const failed = h("span", {
    class: "board-goal-failed",
    text: "\u2716 failed",
  });
  let openButton = null;
  let moveButton = null;
  if (opts.onOpen) {
    // Open the goal dialog.
    openButton = h("button", {
      type: "button",
      class: "board-goal-open",
      text: "Open",
      on: { click: (event) => {
        event.stopPropagation();
        opts.onOpen(goal.id);
      } },
    });
  }
  if (opts.onMove) {
    // Move: the caller's `canMove` rule decides visibility (the
    // server is authoritative for the rest).
    moveButton = h("button", {
      type: "button",
      class: "board-goal-move",
      text: "Move",
      on: { click: (event) => {
        event.stopPropagation();
        opts.onMove(goal.id);
      } },
    });
  }
  const row = h("div", {
    class: "board-goal-row board-goal-" + (goal.column || "?"),
    dataset: { goalId: goal.id },
    on: opts.onRowClick ? { click: (event) => {
      // Clicking the goal opens the goal dialog (the feature card's
      // own click handler must not fire).
      event.stopPropagation();
      opts.onRowClick(goal.id);
    } } : {},
  }, title, column, failed, openButton, moveButton);

  function update(next) {
    row.className = "board-goal-row board-goal-" + (next.column || "?");
    title.textContent = displayName(next);
    column.textContent = GOAL_COLUMN_LABELS[next.column] || next.column || "?";
    failed.hidden = next.column !== "failed";
    if (moveButton) {
      moveButton.hidden = !opts.canMove(next.column);
    }
  }

  update(goal);
  return { key: goal.id, node: row, update };
}

// The shared history-row renderer, used by both the goal and the
// feature dialog (feature history lives in the same card_history
// table). `labels` picks the column-label map: goal columns vs
// feature statuses. Renders date, from \u2192 to, reason, and appends
// \u00b7 exit_status and \u00b7 error when present.
function buildHistoryRow(row, labels) {
  const text = textNode("board-history-text", "");
  const div = h("div", { class: "board-history-row" }, text);

  function update(next) {
    const from = next.from_column
      ? labels[next.from_column] || next.from_column : "\u2014";
    const to = labels[next.to_column] || next.to_column;
    const reason = REASON_LABELS[next.reason] || next.reason || "?";
    const line = metaLine(
      formatDate(next.created) + " \u2014 " + from
        + " \u2192 " + to + " (" + reason + ")",
      next.exit_status,
      next.error);
    text.textContent = line;
  }

  update(row);
  return { key: row.id, node: div, update };
}

// Thin board wrapper: resolves the #board-message element itself so
// board.js and the dialog modules keep calling setMessage(text, severity).
function setMessage(text, severity) {
  domSetMessage(byId("board-message"), text, severity);
}

// anchorEditFormToHeader(anchor, form) — seat the inline edit form's
// floating popover just under the dialog header. The anchor is the
// zero-height .board-edit-anchor node placed right after the header
// row; when a layout engine is available its offsetTop is the header's
// bottom edge relative to the positioned dialog, and the form gets
// that offset as an inline `top` (the CSS fallback docks the popover
// to the dialog body for environments without geometry — the test
// shim, detached nodes). Geometry is purely presentational: a failed
// measurement leaves the CSS fallback in place and is reported via
// logClientError.
function anchorEditFormToHeader(anchor, form) {
  if (!anchor || !form) return;
  try {
    if (!anchor.offsetTop) return;
    if (form.style) form.style.top = anchor.offsetTop + "px";
  } catch (err) {
    if (typeof logClientError === "function") {
      logClientError("board edit form anchor", err);
    }
  }
}
