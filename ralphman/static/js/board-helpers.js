"use strict";

// Shared helpers for board.js: small pure functions and DOM
// builders used by both the feature dialog and the goal dialog. Plain browser script (no modules): loaded before board.js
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
  create: "created", user: "moved by user", agent: "moved by agent",
  scheduler: "scheduler", recovery: "recovery", stop: "stopped",
  status: "status change", attention_set: "needs attention",
  attention_cleared: "attention cleared",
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
  // The icon renders via the html: prop (icon() returns a trusted
  // markup string; a direct h() child would become visible text); the
  // label stays its own text child so tests can address it.
  const failed = h("span", {
    class: "board-goal-failed",
  }, h("span", { html: icon("exclamation-triangle", { size: "sm" }) }),
    " failed");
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

// Resolves the inner .board-dialog panel inside the fixed backdrop
// overlay (position: relative) — the popovers' positioned ancestor —
// falling back to the overlay itself when the inner panel cannot be
// resolved. Measurement must use this element's rect, not the overlay's:
// the overlay spans the whole viewport, so its rect is viewport-relative
// and mixing it with dialog-relative offsets seats the popover in the
// wrong place.
function positionedDialogHost(dialog) {
  if (!dialog) return null;
  const inner = typeof dialog.querySelectorAll === "function"
    ? dialog.querySelectorAll(".board-dialog")
    : null;
  return (inner && inner.length) ? inner[0] : dialog;
}

// Thin board wrapper: resolves the #board-message element itself so
// board.js and the dialog modules keep calling setMessage(text, severity).
function setMessage(text, severity) {
  domSetMessage(byId("board-message"), text, severity);
}

// anchorEditFormToFooter(dialog, button, form) — seat the inline edit
// form's floating popover above the dialog's footer cluster, floating
// upward from the Edit button so the form visually belongs to that
// button rather than to the dialog header. Anchoring strategy: the
// inline `bottom` is resolved against the form's positioned ancestor —
// the inner .board-dialog — so the measurement must come from that
// same element: hostRect.bottom (the dialog's bottom edge) minus the
// button's viewport-relative top, plus the 4px gap. Measuring the
// backdrop overlay instead (it spans the whole viewport) mixes
// viewport coordinates into a dialog-relative offset and seats the
// form far above the dialog. Geometry is purely presentational: when
// no layout engine is available (the test shim, detached nodes) or a
// measurement fails, the CSS fallback (a `bottom` offset clearing the
// footer row) keeps the form above the cluster, and a failed
// measurement is reported via logClientError.
function anchorEditFormToFooter(dialog, button, form) {
  if (!dialog || !button || !form) return;
  try {
    const host = positionedDialogHost(dialog);
    if (!host || !host.getBoundingClientRect
        || !button.getBoundingClientRect) {
      return;
    }
    const hostRect = host.getBoundingClientRect();
    const buttonRect = button.getBoundingClientRect();
    if (!hostRect || !buttonRect) return;
    if (form.style) {
      form.style.bottom = (hostRect.bottom - buttonRect.top + 4) + "px";
    }
  } catch (err) {
    if (typeof logClientError === "function") {
      logClientError("board edit form anchor", err);
    }
  }
}
