"use strict";

// The board's feature-card rendering: the keyed column reconciliation
// (renderBoard), one feature card builder (buildFeatureCard), the
// per-column goal summary (goalSummary), the drag-and-drop handlers
// (onDragStart/End/Over/Drop) and the feature move (endPosition,
// moveFeature). Extracted from board.js so the board shell keeps the
// module state, the dialogs, the SSE wiring and the system controls.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardCardsModule(deps)):
//   el         — the board-column entries from board.js's element map.
//   state      — board.js's board state object (columns, dragging),
//                read by reference.
//   COLUMNS    — the feature column list, shared by board.js.
//   GOAL_COLUMNS, DESC_MAX — the goal-column order and the description
//                snippet cap, shared by board.js.
//   api        — the board API client (same object board.js uses).
//   shared     — accessors shared with the rest of the board module:
//                findFeature(id), renderSystem(), refresh(),
//                openFeature(id), openGoal(id), and cardFlyout — the
//                card three-dots flyout instance (board-card-flyout.js)
//                whose header trigger opens the card's actions
//                (Archive; Stop while running), routed to the shell's
//                seams.
//
// The shared builders it reads as globals live in board-helpers.js
// (buildGoalRow, GOAL_COLUMN_LABELS), dom.js (renderList, renderListInto,
// setHidden, displayName, byId), icons.js (icon), format.js (truncate),
// dom.js (logClientError) — all loaded before this file.

function createBoardCardsModule(deps) {
  const { el, state, COLUMNS, GOAL_COLUMNS, DESC_MAX, api, shared } = deps;
  // Local aliases for the shared accessors board.js hands in.
  const { findFeature, renderSystem, refresh, openFeature, openGoal,
          cardFlyout } = shared;

  // -- board rendering ------------------------------------------------------

  // Keyed rendering (dom.js renderList): every board SSE event refetches
  // and re-renders, but existing cards are updated in place — the node
  // objects survive, so scroll position, hover state and in-flight drags
  // are not destroyed by the churn.
  //
  // The board's columns are reconciled as ONE keyed list, not one
  // renderList call per column: a feature that moves between columns must
  // keep its node, and per-column renderList calls would each only see their own
  // container's children (the draft column would drop the moved card
  // before the running column ever saw it). Instead we build one flat
  // item list in column order and hand it to dom.js renderListInto, which
  // reconciles it against a pool of all cards currently on the board and
  // places each node into the column containerOf() returns.
  function renderBoard() {
    const items = [];
    for (const column of COLUMNS) {
      for (const feature of state.columns[column] || []) {
        items.push({ feature, column, args: [feature, column] });
      }
    }
    renderListInto(
      COLUMNS.map((column) => el.boardColumns[column]),
      items,
      (item) => item.feature.id,
      (item) => buildFeatureCard(item.feature, item.column),
      (item) => el.boardColumns[item.column]);
    renderSystem();
  }

  // One feature card: title, description snippet, needs-attention
  // indicator, goal count + per-column summary, the nested goal list.
  // The header carries only the title and the flyout trigger; the
  // card's actions (Archive; Stop while a loop is in flight) live in
  // the flyout's menu. Built once per feature id; later renders call
  // `update` to mutate the node in place (the dragstart handler reads
  // the current feature
  // and column from the node's dataset, so a moved card keeps working).
  function buildFeatureCard(feature, column) {
    const title = h("div", { class: "board-card-title" });
    // The icon renders via the html: prop (icon() returns a trusted
    // markup string; a direct h() child would become visible text).
    // `update` only toggles `hidden`, so the children survive
    // re-renders, and the label stays a real text node the test
    // harness can address.
    const attention = h("div", {
      class: "board-feature-attention",
      hidden: true,
    }, h("span", { html: icon("exclamation-triangle", { size: "sm" }) }),
      " needs attention");
    const desc = h("div", { class: "board-card-desc" });
    const summary = h("div", { class: "board-feature-summary" });
    // The nested goal list: a compact row per goal (title, column
    // state, failed indicator). Clicking a goal opens the goal dialog.
    // Keyed by goal id, like the columns themselves.
    const goals = h("div", { class: "board-feature-goals" });
    // The card's header row: the title left, the actions right.
    const header = h("div", { class: "board-card-header" });
    // The three-dots actions trigger (the chat row's affordance, on
    // the board): the flyout carries the card's actions (Archive;
    // Stop while the feature's loop runs); the flyout instance
    // (board-card-flyout.js) owns the trigger's markup and the
    // anchored panel.
    header.appendChild(title);
    header.appendChild(cardFlyout.buildTrigger(feature.id));
    const div = h("div", {
      class: "board-card board-feature board-feature-" + column,
      dataset: { featureId: feature.id, column: column },
      // Every feature card is draggable; the server refuses a move out
      // of `running` while a goal loop is in flight.
      draggable: true,
      on: {
        dragstart: (event) => {
          onDragStart(event, findFeature(div.dataset.featureId),
            div.dataset.column);
        },
        dragend: onDragEnd,
        // Right-click anywhere on the card opens the same flyout the
        // three-dots button opens (the native context menu is
        // suppressed), anchored AT THE CURSOR (the chat row's
        // point-anchor contract). The shim events carry plain
        // properties, so clientX/clientY are read with a presence
        // guard — a contextmenu without coordinates opens nothing (a
        // real browser event always carries them). The id is read
        // from the node's dataset at event time so a reused card keeps
        // working across keyed re-renders. The running flag is
        // resolved from the card's column dataset so a right-click on
        // a running card's body offers Stop like its trigger does.
        contextmenu: (event) => {
          if (event.preventDefault) event.preventDefault();
          const point = (typeof event.clientX === "number"
                         && typeof event.clientY === "number")
            ? { x: event.clientX, y: event.clientY } : null;
          if (point) {
            cardFlyout.openFor(div.dataset.featureId, point,
              div.dataset.column === "running");
          }
        },
        // Clicking the card opens the feature dialog.
        click: () => openFeature(div.dataset.featureId),
      },
    }, header, attention, desc, summary, goals);

    function update(next, nextColumn) {
      div.dataset.column = nextColumn;
      div.className = "board-card board-feature board-feature-" + nextColumn;
      title.textContent = displayName(next);
      setHidden(attention, !next.needs_attention);
      desc.textContent = next.description
        ? truncate(next.description, DESC_MAX) : "";
      setHidden(desc, !next.description);
      summary.textContent = goalSummary(next);
      renderList(goals, next.cards || [], (goal) => goal.id,
        (goal) => buildGoalRow(goal, {
          onRowClick: (goalId) => openGoal(goalId),
          onContextMenuStop: true,
        }));
    }

    update(feature, column);
    return { key: feature.id, node: div, update };
  }

  // "3 goals: 1 done, 2 todo" — the per-column goal summary. Empty
  // features read "No goals".
  function goalSummary(feature) {
    const cards = feature.cards || [];
    if (cards.length === 0) return "No goals";
    const counts = {};
    for (const card of cards) counts[card.column] = (counts[card.column] || 0) + 1;
    const parts = [];
    for (const column of GOAL_COLUMNS) {
      if (counts[column]) {
        parts.push(counts[column] + " " + GOAL_COLUMN_LABELS[column]);
      }
    }
    return cards.length + (cards.length === 1 ? " goal: " : " goals: ")
      + parts.join(", ");
  }

  // The nested goal row builder lives in board-helpers.js
  // (buildGoalRow); board.js passes the row-click handler that opens
  // the goal dialog.

  // -- drag and drop --------------------------------------------------------

  function onDragStart(event, feature, column) {
    state.dragging = { id: feature.id, from: column };
    if (event.dataTransfer) {
      try {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", feature.id);
      } catch (err) { /* older test doubles may lack setData */ }
    }
  }

  function onDragEnd() {
    state.dragging = null;
  }

  function onDragOver(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    if (event.dataTransfer) {
      try { event.dataTransfer.dropEffect = "move"; } catch (err) { /* ignore */ }
    }
  }

  function onDrop(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    const drag = state.dragging;
    state.dragging = null;
    const feature = findFeature(drag.id);
    // Dropping a feature back where it started is a no-op (no move call).
    // A feature that moved columns mid-drag is still sent: the server is
    // authoritative and refuses it (e.g. out of running while in flight).
    if (feature && feature.status === column && drag.from === column) return;
    moveFeature(drag.id, column);
  }

  // -- moves -----------------------------------------------------------------

  // Position for a feature dropped at the end of `column`: past the last
  // feature currently there. The server inserts at the midpoint between
  // neighbours (or appends when the slot is past the end).
  function endPosition(column) {
    const features = state.columns[column] || [];
    const last = features[features.length - 1];
    return last ? last.position + 1 : 1;
  }

  // Move a feature to a status (appended at the end). The server is
  // authoritative: on success the SSE `feature_moved` event re-renders
  // the board; on failure the error is shown and the next refresh
  // reconciles.
  async function moveFeature(featureId, status, position) {
    if (position === undefined) position = endPosition(status);
    try {
      await api.moveFeature(featureId, status, position);
      setMessage("");
    } catch (err) {
      logClientError("board move feature", err);
      await refresh();
      setMessage(err.message, "error");
    }
  }

  return { renderBoard, moveFeature, onDragOver, onDrop };
}
