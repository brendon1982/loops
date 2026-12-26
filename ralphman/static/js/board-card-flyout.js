"use strict";

// The feature-card three-dots flyout: the board card header's actions
// popover, mirroring the chat row's flyout (chat-list.js's trigger,
// chat-status.js's anchored menu) on the board surface. One shared
// instance per board module (the trigger button lives in every feature
// card's header but the open menu is one panel at a time, anchored to
// the trigger that opened it).
//
// Plain browser script (no modules): loaded before board-cards.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardCardFlyoutModule(deps)):
//   host  — the append target for the panel: board.js passes the
//           board panel. Positioning measures against `panel` (the
//           helper's host seam stays open separately).
//   panel — the board panel element itself: the positioned ancestor
//           (position: relative in board-cards.css) the shared
//           positioning helper measures the anchor offsets against.
//   onBeforeOpen — optional callback invoked right before the panel is
//           shown: board.js wires the shared popover registry so an
//           open ask-agent menu or edit form closes first — only one
//           board popover is open at a time.
//   onAfterClose  — optional callback invoked after the panel leaves
//           the DOM (close()): registry deregistration.
//   onArchive — (featureId) => void: the "Archive" option's action,
//           wired by board.js to the archive listing module's
//           archive() (the same POST the direct button used).
//   onStop  — (featureId) => void: the "Stop" option's action, wired
//           by board.js to the shared stopFeature seam. The option
//           shows only while the flyout is opened for a RUNNING
//           feature (openFor takes the running flag; the card's
//           header carries title + trigger only).
//   onUnarchive — (featureId) => void: the "Unarchive" option's
//           action, wired by board.js to the archive listing
//           module's unarchive(). The option replaces Archive+Stop
//           on a card opened for an ALREADY ARCHIVED feature
//           (openFor takes the archived flag): an archived feature
//           has no column to archive into and no loop to stop.
//
// openFor(featureId, anchor, ...) takes either anchor: a NODE (the
// three-dots trigger: below-left seat, click-toggle) or a POINT {x, y}
// (a right-click seat: the menu's top-left corner at the cursor, always
// opened fresh — a point carries no identity to toggle against).

function createBoardCardFlyoutModule(deps) {
  const { host, panel, onBeforeOpen, onAfterClose, onArchive, onStop,
          onUnarchive } = deps;

  // The flyout's icon markup: a VERTICAL three-dots glyph (the chat
  // row's trigger idiom), built once as a trusted constant string and
  // shared by every card's trigger.
  const triggerIcon = icon("ellipsis-vertical");

  // The open panel node, or null when closed. One flyout is open at a
  // time; opening a second trigger closes the first.
  let menuPanel = null;

  function close() {
    if (!menuPanel) return;
    const node = menuPanel;
    menuPanel = null;
    if (node.parentNode) node.parentNode.removeChild(node);
    // Registry bookkeeping (board.js wires it): a closed flyout must
    // leave the active set so the registry's close entries stay
    // truthful.
    if (onAfterClose) onAfterClose();
  }

  // One flyout option: the label, plus the click that stops the
  // bubble (the option's click must not reach the document-level
  // outside-click listener), closes the menu and runs the action.
  function menuOption(label, action) {
    return h("button", {
      type: "button",
      class: "board-card-flyout-item",
      text: label,
      on: { click: (event) => {
        if (event && event.stopPropagation) event.stopPropagation();
        close();
        action();
      } },
    });
  }

  function buildMenu(featureId, running, archived) {
    const menu = h("div", { class: "board-card-flyout popover" });
    // An archived card's options: Unarchive alone (the caller passes
    // the archived flag — board-archive.js's cards are always
    // archived, the live card's are not).
    if (archived) {
      menu.appendChild(menuOption("Unarchive", () => onUnarchive(featureId)));
      return menu;
    }
    // The live card's options: Archive always; Stop only while the
    // feature's loop runs (the caller passes the running flag — the
    // card knows its column, the module does not).
    menu.appendChild(menuOption("Archive", () => onArchive(featureId)));
    if (running) menu.appendChild(menuOption("Stop", () => onStop(featureId)));
    return menu;
  }

  // Open the card's flyout, anchored to the trigger button that asked
  // for it, or to a POINT {x, y} (a right-click seat — the chat row's
  // point-anchor contract): the panel is appended to the board panel
  // (position: relative), then the shared positioning helper
  // (popover-position.js) seats it below-left of a trigger node or the
  // menu's top-left corner at the point, with viewport-safe flip/shift.
  // Environments without a layout engine (the test shim) report zero
  // rects and the CSS fallback seating stands — same discipline as
  // board-action-menu.js.
  function openFor(featureId, anchor, running, archived) {
    // A POINT anchor ({x, y} — a right-click seat) carries no node
    // identity: there is no toggle, the panel always opens fresh (any
    // open panel closes first).
    const isPoint = typeof anchor.x === "number"
      && typeof anchor.y === "number";
    const already = !isPoint && menuPanel && menuPanel.anchor === anchor;
    close();
    if (already) return;
    // One popover at a time: an open ask-agent menu or edit form
    // (in any dialog) closes before this flyout opens. Without the
    // seam the flyout just opens.
    if (onBeforeOpen) onBeforeOpen();
    const menu = buildMenu(featureId, running, archived);
    menu.anchor = anchor;
    menuPanel = menu;
    host.appendChild(menu);
    if (isPoint) {
      // The point seat (the chat row's contract): the menu's top-left
      // corner at the cursor, with viewport-edge flips.
      positionAnchoredPopover(menu, {
        host: panel,
        anchor: { x: anchor.x, y: anchor.y },
        side: "bottom-right",
        gap: 4,
      });
    } else if (anchor) {
      positionAnchoredPopover(menu, {
        host: panel,
        anchor: anchor,
        side: "below-left",
        shift: true,
        gap: 4,
      });
    }
  }

  // The card header's three-dots trigger: a plain vertical-ellipsis
  // icon with no button chrome (board-cards.css), built per card. Its
  // click stops propagation so the card's open-dialog click never
  // fires, then opens this card's flyout anchored to the trigger. The
  // trigger reads the card node's column from its dataset at click
  // time (board-cards.js updates the column in place on every render,
  // so a card that moved to running offers Stop without a rebuild).
  // h()'s plain-property path cannot set aria-label (the hyphenated
  // key would land as an own property, not an attribute); it is set
  // the way the partial does (the chat-list.js precedent).
  function buildTrigger(featureId, archived) {
    const trigger = h("button", {
      type: "button",
      class: "board-card-flyout-button icon-only",
      title: "Feature actions",
      html: triggerIcon,
      on: { click: (event) => {
        if (event.stopPropagation) event.stopPropagation();
        openFor(featureId, trigger, isRunning(trigger), archived);
      } },
    });
    trigger.setAttribute("aria-label", "Feature actions");
    return trigger;
  }

  // The `archived` flag is the caller's (board-archive.js builds the
  // archive card's trigger with it; board-cards.js leaves it unset),
  // because the module cannot tell an archived card from a live one:
  // an archive card carries no `column` dataset at all.
  //
  // Whether the card is in the running column: the column lives on
  // the card node's dataset (board-cards.js sets it on build AND in
  // place on update), so the read reflects the current state even on
  // a card that moved columns since the build. Takes the card node
  // or any descendant (the trigger walks up from its button).
  function isRunning(node) {
    while (node) {
      if (node.hasClass && node.hasClass("board-card")) {
        return !!(node.dataset && node.dataset.column === "running");
      }
      node = node.parentNode;
    }
    return false;
  }

  function wireOutside() {
    document.addEventListener("click", (event) => {
      if (!menuPanel) return;
      if (event.target === menuPanel
          || (menuPanel.contains && menuPanel.contains(event.target))) return;
      close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  return { openFor, close, buildTrigger, wireOutside };
}