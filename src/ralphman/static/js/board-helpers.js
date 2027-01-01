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

// truncate and formatDate live in format.js; isAtBottom, scrollBottom,
// textNode, renderEmpty, makeToggle, setHidden, domSetMessage,
// createSeqTracker and loadGuarded live in dom.js (loaded before this
// file).

// History-row reason labels (card_history.reason), shared by both
// dialogs' history tabs via buildHistoryRow. ``worktree_created`` is
// feature-only (the goal dialog never renders it): the feature
// dialog's local builder (board-feature-history.js) owns its line
// shape — the shared builder's label is the fallback only.
const REASON_LABELS = {
  create: "created", user: "moved by user", agent: "moved by agent",
  scheduler: "scheduler", recovery: "recovery", stop: "stopped",
  status: "status change", attention_set: "needs attention",
  attention_cleared: "attention cleared",
  worktree_created: "worktree created",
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

// One nested goal row: title, the failed/queued indicators (left of
// the status label), and the right-aligned column status. Built once
// per goal id; later renders call `update` to mutate it in place
// (the renderList keyed contract in dom.js). `options` carries the
// view-specific extras:
//   onRowClick(goalId) — row click handler (both dialogs open the goal
//     dialog from the row itself).
//   onMove(goalId) — the Move button (feature dialog only).
//   canMove(column) — the Move button's visibility rule.
//   onContextMenuStop — true swallows the row's contextmenu (no
//     preventDefault) so the card's flyout handler never sees it —
//     goal-row context menus are reserved for future work.
// The `blocked` flag (payload-provided, todo goals only) drives the
// queued indicator (the display label is "queued"); the payload arrives in predicted run order and
// renderList renders it verbatim — the row never sorts.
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
  // Queued state (todo goal waiting on an unmet dependency): same
  // indicator idiom as failed, warning paint (calmer than the failed
  // treatment). The row itself carries board-goal-queued-row so a
  // queued chain scans as a group (faint row tint, CSS). The icon is
  // aria-hidden decorative — the visible " queued" label names the
  // state, mirroring the failed span.
  const queued = h("span", {
    class: "board-goal-queued",
  }, h("span", { html: icon("pause-circle", { size: "sm" }) }),
    " queued");
  let moveButton = null;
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
  const rowHandlers = {};
  if (opts.onRowClick) {
    rowHandlers.click = (event) => {
      // Clicking the goal opens the goal dialog (the feature card's
      // own click handler must not fire).
      event.stopPropagation();
      opts.onRowClick(goal.id);
    };
  }
  if (opts.onContextMenuStop) {
    rowHandlers.contextmenu = (event) => {
      // Goal-row context menus are reserved for future work: the row
      // swallows the contextmenu so the card's flyout handler never
      // sees it. No preventDefault — the native menu stands for now.
      event.stopPropagation();
    };
  }
  const row = h("div", {
    class: "board-goal-row board-goal-" + (goal.column || "?"),
    dataset: { goalId: goal.id },
    on: rowHandlers,
  }, title, failed, queued, column, moveButton);

  function update(next) {
    row.className = "board-goal-row board-goal-" + (next.column || "?");
    title.textContent = displayName(next);
    column.textContent = GOAL_COLUMN_LABELS[next.column] || next.column || "?";
    failed.hidden = next.column !== "failed";
    // The flag only means something on a todo goal; other columns
    // never show it (the server may carry it, the display ignores it).
    const showQueued = next.column === "todo" && next.blocked;
    queued.hidden = !showQueued;
    row.classList.toggle("board-goal-queued-row", showQueued);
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

// Thin dialog wrapper: resolves the dialog's own status line (#goal-
// message / #feature-message) so each dialog module keeps a single
// local setMessage(text, severity) call for its messages. Board-level
// outcomes surface as toasts (toast.js) instead of a shared line.
function setDialogMessage(id, text, severity) {
  domSetMessage(byId(id), text, severity);
}

// createBoardPopoverRegistry() — the board's single active-popover
// bookkeeping. The board's popovers (each dialog's ask-agent menu and
// inline edit form) are created once per page, so a board-scoped
// registry enforces one-open-at-a-time globally: opening ask-agent
// closes an open edit popover and vice versa, in any dialog. The scope
// matches the ask-agent menu's own behavior (its instance state lives
// per menu, not per open); only the exclusivity link is shared.
//
// Each registrant is { key, close }. register(key, closeFn) installs
// the NEW entry before closing the previous one for the same key:
// the previous close closure re-renders its popover state, which can
// re-enter register() with a replacement entry — the replacement
// becomes the current entry, and the install-first ordering guarantees
// the freshly installed entry (not the stale one being replaced) is
// what later closes reach. Both calls return unregister closures that
// only act when the registry still holds that exact entry, so a stale
// handle (from a replaced or already-closed registrant) is a no-op.
function createBoardPopoverRegistry() {
  const active = new Map();
  return {
    register(key, closeFn) {
      const previous = active.get(key);
      const entry = { key, close: closeFn };
      active.set(key, entry);
      if (previous && previous !== entry) previous.close();
      return () => {
        if (active.get(key) === entry) active.delete(key);
      };
    },
    closeOthers(openKey) {
      for (const [key, entry] of active) {
        if (key !== openKey) entry.close();
      }
    },
  };
}

// createBoardIconButtons() — the static icon-button table (built once
// per board module): [button, markup, prepend] rows for every
// icon-adorned control, from icon() constants only (no user data — the
// trusted-markup innerHTML rule in dom.js). Icon-only buttons keep
// their aria-label + title in the partial. paintIconButtons() fills
// each empty button once: the .icon guard makes a re-wire a no-op, and
// the innerHTML concat is safe because the parsed label is plain text
// and every markup string is a trusted constant. The Edit toggles are
// painted here too; their dialogs own the label flip while the edit
// form is open.
function createBoardIconButtons(buttons) {
  const table = [
    // System: play before the Start label, stop before the Stop label.
    [buttons.btnSystemStart, icon("play"), true],
    [buttons.btnSystemStop, icon("stop"), true],
    // Ask agent: question-mark-circle before the (empty) icon-only label.
    [buttons.btnFeatureAskAgent, icon("question-mark-circle"), true],
    [buttons.btnGoalAskAgent, icon("question-mark-circle"), true],
    // Force progress: flag before the (empty) icon-only label.
    [buttons.btnGoalForceProgress, icon("flag"), true],
    // Stop: plain square stop before the label (dialog + system variants).
    [buttons.btnFeatureStop, icon("stop"), true],
    [buttons.btnGoalStop, icon("stop"), true],
    // Archive: archive-box on the dialog's Archive button (icon-only;
    // the partial owns the aria-label, title and empty content).
    [buttons.btnFeatureArchive, icon("archive-box"), true],
    // Close: icon-only compact buttons (the partial owns the
    // aria-label, title and empty content).
    [buttons.btnFeatureClose, icon("x-mark"), true],
    [buttons.btnGoalClose, icon("x-mark"), true],
  ];
  const toggles = [buttons.btnFeatureEdit, buttons.btnGoalEdit];
  return function paintIconButtons() {
    for (const [button, markup, prepend] of table) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = prepend
        ? markup + button.innerHTML : button.innerHTML + markup;
    }
    for (const button of toggles) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = icon("pencil-square");
    }
  };
}

// anchorEditFormToHeader(dialog, button, form) — seat the inline edit
// form's floating popover directly against its Edit button, using the
// same anchoring convention as the ask-agent menu: both inline offsets
// are resolved against the form's positioned ancestor (the inner
// .board-dialog), so the form's top edge lands 4px below the button's
// bottom edge and its left edge aligns with the button's left edge
// (left = button.left - host.left, top = button.bottom - host.top + 4).
// Measuring the backdrop overlay instead (it spans the whole viewport)
// mixes viewport coordinates into a dialog-relative offset and seats
// the form far below the dialog (or detached at the far left). The
// ask-agent menu module (board-action-menu.js) measures the same way;
// the two popovers must stay anchored identically. Geometry is purely
// presentational: when no layout engine is available (the test shim,
// detached nodes) or a measurement fails, the CSS fallback (a `top`
// offset clearing the header row) keeps the form below the cluster,
// and a failed measurement is reported via logClientError.
// anchorEditFormToHeader(dialog, button, form) — seat the inline edit
// form's floating popover directly against its Edit button through the
// shared positioning helper (popover-position.js), the same
// anchoring convention as the ask-agent menu (board-action-menu.js):
// the form's top edge lands 4px below the button's bottom edge and
// its left edge aligns with the button's left edge, measured against
// the form's positioned ancestor (the inner .board-dialog, resolved
// via positionedDialogHost — measuring the viewport-spanning overlay
// instead would seat the form in the wrong place). The helper flips
// the form above the button near the viewport bottom (whose seat is
// the form's CSS fallback, top: 0 on the host). A failed measurement
// is reported via logClientError; the CSS fallback otherwise stands
// when no layout engine is available (the test shim, detached nodes).
function anchorEditFormToHeader(dialog, button, form) {
  if (!dialog || !button || !form) return;
  try {
    const host = positionedDialogHost(dialog);
    if (!host) return;
    // The form lives in the dialog partial's own DOM (the dialogs
    // toggle it via the hidden attribute); only the measured offsets
    // move it — the helper never relocates the node.
    positionAnchoredPopover(form, {
      host,
      anchor: button,
      side: "below-left",
      gap: 4,
    });
  } catch (err) {
    if (typeof logClientError === "function") {
      logClientError("board edit form anchor", err);
    }
  }
}

