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
//   host  — the positioned ancestor + append target for the panel:
//           board.js passes the board panel (position: relative in
//           board-cards.css). The anchors are measured against it.
//   panel — the board panel element itself, measured for the anchor
//           offsets (passed separately so the host seam stays open).
//   onBeforeOpen — optional callback invoked right before the panel is
//           shown: board.js wires the shared popover registry so an
//           open ask-agent menu or edit form closes first — only one
//           board popover is open at a time.
//   onAfterClose  — optional callback invoked after the panel leaves
//           the DOM (close()): registry deregistration.
//   onArchive — (featureId) => void: the "Archive" option's action,
//           wired by board.js to the archive listing module's
//           archive() (the same POST the direct button used).

function createBoardCardFlyoutModule(deps) {
  const { host, panel, onBeforeOpen, onAfterClose, onArchive } = deps;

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

  function buildMenu(featureId) {
    const menu = h("div", { class: "board-card-flyout popover" });
    // A live card carries exactly one option today: Archive. The
    // dialog and archive-view surfaces have their own actions.
    menu.appendChild(menuOption("Archive", () => onArchive(featureId)));
    return menu;
  }

  // Open the card's flyout, anchored to the trigger button that asked
  // for it: the panel is appended to the board panel (position:
  // relative) and the trigger's measured rect sets the offsets, with
  // the CSS fallback seating it at the panel's top-right in
  // environments without layout (the test shim — same discipline as
  // board-action-menu.js).
  function openFor(featureId, trigger) {
    // Toggle: clicking the OPEN flyout's own trigger closes it; any
    // other trigger (including the same trigger while a DIFFERENT
    // panel is open) opens this card's flyout anchored to it.
    const already = menuPanel && menuPanel.anchor === trigger;
    close();
    if (already) return;
    // One popover at a time: an open ask-agent menu or edit form
    // (in any dialog) closes before this flyout opens. Without the
    // seam the flyout just opens.
    if (onBeforeOpen) onBeforeOpen();
    const menu = buildMenu(featureId);
    menu.anchor = trigger;
    menuPanel = menu;
    if (trigger && trigger.getBoundingClientRect
        && panel && panel.getBoundingClientRect) {
      const triggerRect = trigger.getBoundingClientRect();
      const panelRect = panel.getBoundingClientRect();
      if (triggerRect && panelRect) {
        menu.style.left = (triggerRect.left - panelRect.left) + "px";
        menu.style.top = (triggerRect.bottom - panelRect.top + 4) + "px";
      }
    }
    host.appendChild(menu);
  }

  // The card header's three-dots trigger: a plain vertical-ellipsis
  // icon with no button chrome (board-cards.css), built per card. Its
  // click stops propagation so the card's open-dialog click never
  // fires, then opens this card's flyout anchored to the trigger.
  // h()'s plain-property path cannot set aria-label (the hyphenated
  // key would land as an own property, not an attribute); it is set
  // the way the partial does (the chat-list.js precedent).
  function buildTrigger(featureId) {
    const trigger = h("button", {
      type: "button",
      class: "board-card-flyout-button icon-only",
      title: "Feature actions",
      html: triggerIcon,
      on: { click: (event) => {
        if (event.stopPropagation) event.stopPropagation();
        openFor(featureId, trigger);
      } },
    });
    trigger.setAttribute("aria-label", "Feature actions");
    return trigger;
  }

  // One document-level listener per board module: outside clicks
  // (anything outside the open menu — the option clicks stop
  // propagation, and a card trigger click stops before the document
  // sees it) and Escape close the flyout.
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