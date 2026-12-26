"use strict";

// The board's archive view mode: the header's archive toggle (which
// flips to a back button while the view shows), the view flip and the
// wrapping archive listing's render. Mirrors chat-status.js (the chat
// sidebar's per-status view-mode machinery) over the board:
// state.viewMode is "board" or "archive"; while the archive view
// shows, the four Kanban columns and the system Start/Stop switch give
// way to exactly ONE button — the toggle as the back button — and the
// search strip plus the archive column show. There is no cross-view
// navigation (the same rule chat follows): the only route between
// views is back to the board first.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardArchiveModule(deps)):
//   el    — the board.js element map (btnBoardArchive, boardColumns,
//           btnSystemStart/Stop, systemStatus, boardArchiveSearch,
//           boardArchiveList).
//   state — the board.js state object (state.viewMode,
//           state.archiveFeatures), read by reference.
//   list  — the paging/list module (board-archive-list.js): enter/
//           exit drive the first page and the fetch teardown;
//           archive/unarchive are the card actions.
//   renderBoard — the shell's render entry point: the mode flip ends
//           in a full renderBoard() so the header, the columns and
//           the listing stay one consistent mirror.
//   openFeature(featureId) — the shell's feature-dialog seam (the
//           archive card's click path).

// The description snippet cap on an archive card (board.js's DESC_MAX).
const ARCHIVE_DESC_MAX = 160;

function createBoardArchiveModule(deps) {
  const { el, state, list, renderBoard, openFeature } = deps;

  function isArchiveView() {
    return state.viewMode === "archive";
  }

  // Mirror the view mode into the view: in archive mode the Kanban
  // columns and the system switch hide, the search strip and the
  // archive column show, and the header cluster carries exactly ONE
  // button — the toggle flipped to its back state (aria-label + title
  // + glyph). In board mode everything returns. The paint is idempotent
  // (a pure mirror of the mode), so the refresh path can run it freely.
  function paint() {
    const archive = isArchiveView();
    // The four-column grid wrapper (the partial's .board-columns) hides
    // as a whole; the per-column map stays untouched.
    setHidden(el.boardColumnsGrid, archive);
    setHidden(el.systemStatus, archive);
    // The Start/Stop switch belongs to the live board. renderSystem
    // (board-system.js) owns each button's disabled state and Stop's
    // running-visibility; this paint mirrors that rule and adds the
    // archive hide on top, so the switch never leaks into the archive
    // view and never outlives a mode flip (paint runs last in toggle).
    setHidden(el.btnSystemStart, archive);
    setHidden(el.btnSystemStop, archive || !state.system.running);
    setHidden(el.boardArchiveSearch, !archive);
    setHidden(el.boardArchiveView, !archive);
    if (el.btnBoardArchive) {
      const label = archive ? "Back to board" : "Show archived features";
      el.btnBoardArchive.setAttribute("aria-label", label);
      el.btnBoardArchive.setAttribute("title", label);
      // The button is icon-only and empty (the partial's contract):
      // the glyph is the whole label, so it replaces any prior markup
      // rather than concatenating.
      el.btnBoardArchive.innerHTML =
        icon(archive ? "arrow-left" : "archive-box");
    }
  }

  // Flip the view mode (or back to the board when the archive view is
  // already showing) and re-render. Entering loads a fresh first page
  // through the list module; leaving drops the archive fetch. The paint
  // runs LAST: renderBoard ends in renderSystem(), whose Stop-visibility
  // rule is state-based — painting before it would let the system
  // render's show rule overwrite the archive hide.
  async function toggle() {
    if (isArchiveView()) {
      state.viewMode = "board";
      list.exit();
    } else {
      state.viewMode = "archive";
      await list.enter();
    }
    renderBoard();
    paint();
  }

  // -- archive listing render -------------------------------------------------

  // One archived-feature card: the same feature-card chrome as the
  // board (a header row with the title, description snippet, an
  // attention indicator), minus drag (the archive view has no columns
  // to reorder into). Clicking the card opens the feature dialog — the
  // same dialog path as a board card; the lean archived row carries no
  // goal payload, and the dialog fetches the full record itself.
  function buildArchiveCard(feature) {
    // The card's header row: the title left, the Unarchive trigger
    // right (the live card's .board-card-header idiom — a chrome-less
    // icon at rest muted, hover lightening it to the normal text
    // color; board-cards.css).
    const title = h("div", { class: "board-card-title" });
    const header = h("div", { class: "board-card-header" });
    // The icon renders via the html: prop (icon() returns a trusted
    // markup string; a direct h() child would become visible text).
    const attention = h("div", {
      class: "board-feature-attention",
      hidden: true,
    }, h("span", { html: icon("exclamation-triangle", { size: "sm" }) }),
      " needs attention");
    const desc = h("div", { class: "board-card-desc" });
    // The Unarchive trigger: an icon-only button with no button
    // chrome. h()'s plain-property path cannot set aria-label (the
    // hyphenated key would land as an own property, not an attribute);
    // it is set the way the partial does (the flyout trigger's
    // precedent in board-card-flyout.js).
    const unarchive = h("button", {
      type: "button",
      class: "board-card-unarchive-button",
      title: "Unarchive this feature",
      html: icon("archive-box"),
      on: { click: (event) => {
        event.stopPropagation();
        list.unarchive(div.dataset.featureId);
      } },
    });
    unarchive.setAttribute("aria-label", "Unarchive this feature");
    header.appendChild(title);
    header.appendChild(unarchive);
    const div = h("div", {
      class: "board-card board-feature board-feature-archived",
      dataset: { featureId: feature.id },
      on: { click: () => openFeature(div.dataset.featureId) },
    }, header, attention, desc);

    function update(next) {
      title.textContent = displayName(next);
      setHidden(attention, !next.needs_attention);
      desc.textContent = next.description
        ? truncate(next.description, ARCHIVE_DESC_MAX) : "";
      setHidden(desc, !next.description);
    }

    update(feature);
    return { key: feature.id, node: div, update };
  }

  // Render the wrapping archive listing (keyed by feature id, the
  // same renderList contract as the columns). The server's updated-DESC
  // order is authoritative; pages are never re-sorted.
  function renderArchive() {
    renderList(el.boardArchiveList, state.archiveFeatures || [],
      (feature) => feature.id, buildArchiveCard);
  }

  function wire() {
    if (el.btnBoardArchive) {
      el.btnBoardArchive.addEventListener("click", toggle);
    }
    list.wireSearch();
    paint();
  }

  return { toggle, paint, renderArchive, wire, isArchiveView };
}
