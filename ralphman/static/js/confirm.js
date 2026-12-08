"use strict";

// In-app confirmation dialogue. Replaces the browser's blocking
// confirm() dialog with a modal rendered inside the page, so the user
// stays in the app when confirming destructive actions (e.g. deleting
// a chat or a goal).

function createConfirmModule(deps) {
  const { el } = deps;

  let pending = null; // { resolve } of the awaiting caller
  let opener = null;  // element that had focus when the modal opened

  function wire() {
    el.confirmOk.addEventListener("click", () => settle(true));
    el.confirmCancel.addEventListener("click", () => settle(false));
    el.confirmOverlay.addEventListener("click", (event) => {
      // Clicking the backdrop (not the modal itself) cancels.
      if (event.target === el.confirmOverlay) settle(false);
    });
  }

  function settle(result) {
    el.confirmOverlay.hidden = true;
    const caller = pending;
    pending = null;
    // Return focus to whatever opened the dialogue, if we still know it.
    const restore = opener;
    opener = null;
    if (restore && typeof restore.focus === "function") restore.focus();
    if (caller) caller.resolve(result);
  }

  // Ask the user to confirm an action. Resolves true when confirmed,
  // false when cancelled. Only one dialogue can be open at a time; a new
  // request while one is pending cancels the previous one.
  function ask(message, options) {
    options = options || {};
    if (pending) settle(false);
    // Remember the element that opened the dialogue so focus can be
    // returned to it when the modal closes.
    const active = typeof document !== "undefined" ? document.activeElement : null;
    opener = active && typeof active.focus === "function" ? active : null;
    el.confirmMessage.textContent = message;
    el.confirmOk.textContent = options.confirmLabel || "Delete";
    el.confirmOverlay.hidden = false;
    // Move focus into the modal so keyboard users land on the action.
    if (typeof el.confirmOk.focus === "function") el.confirmOk.focus();
    return new Promise((resolve) => {
      pending = { resolve };
    });
  }

  return { ask, wire };
}
