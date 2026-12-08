"use strict";

// In-app confirmation dialogue. Replaces the browser's blocking
// confirm() dialog with a modal rendered inside the page, so the user
// stays in the app when confirming destructive actions (e.g. deleting
// a chat or a goal).

function createConfirmModule(deps) {
  const { el } = deps;

  let pending = null; // { resolve } of the awaiting caller

  function wire() {
    el.confirmOk.addEventListener("click", () => settle(true));
    el.confirmCancel.addEventListener("click", () => settle(false));
    el.confirmOverlay.addEventListener("click", (event) => {
      // Clicking the backdrop (not the modal itself) cancels.
      if (event.target === el.confirmOverlay) settle(false);
    });
  }

  function settle(result) {
    el.confirmOverlay.classList.add("hidden");
    const caller = pending;
    pending = null;
    if (caller) caller.resolve(result);
  }

  // Ask the user to confirm an action. Resolves true when confirmed,
  // false when cancelled. Only one dialogue can be open at a time; a new
  // request while one is pending cancels the previous one.
  function ask(message, options) {
    options = options || {};
    if (pending) settle(false);
    el.confirmMessage.textContent = message;
    el.confirmOk.textContent = options.confirmLabel || "Delete";
    el.confirmOverlay.classList.remove("hidden");
    return new Promise((resolve) => {
      pending = { resolve };
    });
  }

  return { ask, wire };
}
