"use strict";

// The board's feature-card rendering: the keyed column reconciliation
// (renderBoard), one feature card builder (buildFeatureCard), the
// per-column goal summary (goalSummary), the drag-and-drop handlers
// (onDragStart/End/Over/Drop) with the drop-position placeholder, and
// the feature move (endPosition, dropPosition, moveFeature). Extracted
// from board.js so the board shell keeps the module state, the dialogs,
// the SSE wiring and the system controls.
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
            div.dataset.column, div);
        },
        dragend: (event) => onDragEnd(event, div),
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

  function onDragStart(event, feature, column, node) {
    state.dragging = { id: feature.id, from: column };
    // The grab cursor becomes grabbing while the drag is in flight
    // (cleared on dragend, which receives the same node). The dragged
    // card's measured height becomes the drop placeholder's height.
    if (node) {
      if (node.classList) node.classList.add("dragging");
      const rect = typeof node.getBoundingClientRect === "function"
        ? node.getBoundingClientRect() : null;
      state.dragging.height = rect ? rect.height : 0;
    }
    if (event.dataTransfer) {
      try {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", feature.id);
      } catch (err) { /* older test doubles may lack setData */ }
    }
  }

  // -- the drop placeholder -------------------------------------------------

  // One reusable placeholder node per drag: a dashed-outline slot at
  // the computed insertion index of the column list. The node is
  // created on first dragover into a column and removed on dragend or
  // drop; a keyed re-render may have moved or detached the list
  // meanwhile, so every dragover re-seats it (the scan below reads
  // live children, so a re-rendered list computes the right index
  // automatically).

  // The column list's candidate cards in DOM order: the feature cards
  // that occupy slots. The placeholder itself is never a candidate,
  // and the dragged card is excluded -- it does not hold a slot of
  // its own, so the index space matches the column's feature list
  // (state order) minus the dragged feature, which is what drop
  // position and the same-index no-op guard are computed against.
  function candidateCards(list) {
    if (!list) return [];
    const dragged = state.dragging ? state.dragging.id : null;
    return Array.from(list.children).filter((child) =>
      child !== state.dropPlaceholder && child.hasClass("board-card")
      && !(dragged !== null && child.dataset.featureId === dragged));
  }

  function placeDropPlaceholder(column, index) {
    const list = el.boardColumns[column];
    if (!list) return;
    let node = state.dropPlaceholder;
    if (!node) {
      node = document.createElement("div");
      node.className = "board-drop-placeholder";
      state.dropPlaceholder = node;
    }
    const height = state.dragging && state.dragging.height;
    node.style.height = height ? height + "px" : "";
    const cards = candidateCards(list);
    list.insertBefore(node, cards[index] || null);
  }

  // The insertion index for a pointer at clientY: the number of
  // candidate cards whose vertical midpoint the pointer is above.
  function dropIndex(list, clientY) {
    const y = typeof clientY === "number" ? clientY : 0;
    let index = 0;
    for (const child of candidateCards(list)) {
      const rect = typeof child.getBoundingClientRect === "function"
        ? child.getBoundingClientRect() : null;
      // The harness's fake elements carry no layout (no
      // getBoundingClientRect): a missing rect skips the card instead
      // of counting it. A real browser always has one.
      if (rect && y > rect.top + rect.height / 2) index++;
    }
    return index;
  }

  // Remove the placeholder and clear the dragging class. Every path
  // out of a drag (dragend, drop, and drop on a different column)
  // routes here, so no orphan can survive a cancelled drag; a dragend
  // after a keyed re-render detached the card still cleans up via the
  // stored node reference.
  function clearDragArtifacts(node) {
    if (node && node.classList) node.classList.remove("dragging");
    const placeholder = state.dropPlaceholder;
    state.dropPlaceholder = null;
    if (placeholder && placeholder.parentNode) {
      placeholder.parentNode.removeChild(placeholder);
    }
  }

  function onDragEnd(event, node) {
    clearDragArtifacts(node);
    state.dragging = null;
  }

  function onDragOver(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    if (event.dataTransfer) {
      try { event.dataTransfer.dropEffect = "move"; } catch (err) { /* ignore */ }
    }
    placeDropPlaceholder(column, dropIndex(el.boardColumns[column],
      event.clientY));
  }

  function onDrop(event, column, node) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    const drag = state.dragging;
    const list = el.boardColumns[column];
    let index = 0;
    if (list && state.dropPlaceholder) {
      // The slot index in the candidate space (the dragged card
      // excluded): the number of candidate cards seated before the
      // placeholder in the list -- the same space the placeholder was
      // seated in and that dropPosition and the same-index guard
      // compute against.
      const candidates = candidateCards(list);
      let seen = false;
      for (const child of Array.from(list.children)) {
        if (child === state.dropPlaceholder) { seen = true; break; }
        if (candidates.includes(child)) index++;
      }
      if (!seen) index = candidates.length;
    }
    clearDragArtifacts(node);
    state.dragging = null;
    const feature = findFeature(drag.id);
    if (!feature) {
      moveFeature(drag.id, column);
      return;
    }
    if (feature.status === column && drag.from === column) {
      // Same column: dropping back at the card's own index changes
      // nothing (no move call). The dragged card does not occupy a
      // slot of its own (dropIndex excludes it), so its index is its
      // position in the column's feature list -- the state order, not
      // the DOM order (which still holds the dragged card's node).
      // A feature that moved columns mid-drag is still sent: the
      // server is authoritative and refuses it (e.g. out of running
      // while in flight).
      const features = state.columns[column] || [];
      const ownIndex = features.findIndex((f) => f.id === drag.id);
      if (ownIndex !== -1 && index === ownIndex) return;
    }
    moveFeature(drag.id, column, dropPosition(column, index, feature));
  }

  // -- moves -----------------------------------------------------------------

  // Position for a feature dropped at the end of `column`: past the last
  // feature currently there. The server sets the position as given; a
  // midpoint value lands between neighbours, a larger one appends.
  function endPosition(column) {
    const features = state.columns[column] || [];
    const last = features[features.length - 1];
    return last ? last.position + 1 : 1;
  }

  // The REAL position for a feature dropping at slot `index` of
  // `column` (the placeholder's index among the column's cards, the
  // dragged feature excluded — it does not occupy its own slot).
  // The server inserts at the midpoint between neighbours; past the
  // end it appends. The column's features are taken in state order
  // minus the dragged one, matching the rendered card order.
  function dropPosition(column, index, feature) {
    const features = (state.columns[column] || [])
      .filter((f) => f.id !== feature.id);
    const at = Math.max(0, Math.min(index, features.length));
    const before = features[at - 1];
    const after = features[at];
    if (before && after) return (before.position + after.position) / 2;
    if (after) return after.position - 1;
    if (before) return before.position + 1;
    return 1; // empty column: the server normalizes the position
  }

  // Move a feature to a status (appended at the end). The server is
  // authoritative: on success the SSE `feature_moved` event re-renders
  // the board; on failure the error surfaces as a toast and the next
  // refresh reconciles.
  async function moveFeature(featureId, status, position) {
    if (position === undefined) position = endPosition(status);
    try {
      await api.moveFeature(featureId, status, position);
    } catch (err) {
      logClientError("board move feature", err);
      await refresh();
      toast(err.message, "error");
    }
  }

  return { renderBoard, moveFeature, onDragOver, onDrop };
}
