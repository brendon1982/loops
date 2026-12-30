"use strict";

// The shared dismissal discipline for the anchored popover menus
// (chat-message-menu.js, log-call-menu.js): ONE document-level click
// listener closes the open panel on an outside click (menu-internal
// clicks stop propagation at the row, so they never reach it), and ONE
// document-level keydown listener closes it on Escape. Both menu
// modules keep their own panel/anchor state and build their own rows —
// what they share is purely the dismissal wiring.
//
// Plain browser script (no modules): the factories are called at page
// boot (inside each menu module's open path), past every declaration.
//
// Closure dependencies are explicit (createPopoverMenuDismissModule()):
//   getPanel — the menu module's current open panel node, or null when
//             closed. Read by reference on every event, so the menu's
//             close()/re-open never needs to touch this module.
//   close — the menu module's close(): removes the panel from the DOM.
//
// wire() is idempotent: repeated calls install nothing, so a view
// module may re-run its own wire() seam freely.

function createPopoverMenuDismissModule(deps) {
  const { getPanel, close } = deps || {};
  let wired = false;

  // Installs the two document-level listeners once. Every listener is
  // inert while no menu is open (getPanel() reports null), so the
  // menu lifecycle needs no listener bookkeeping of its own.
  function wire() {
    if (wired) return;
    wired = true;
    document.addEventListener("click", (event) => {
      const panel = getPanel();
      if (!panel) return;
      if (event.target === panel
          || (panel.contains && panel.contains(event.target))) {
        return;
      }
      close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  return { wire };
}
