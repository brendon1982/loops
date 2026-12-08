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
    if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
      document.addEventListener("keydown", onKeydown);
    }
  }

  // Escape cancels the dialogue (same as clicking Cancel). Tab / Shift+Tab
  // are trapped inside the modal so focus cannot reach the page behind it.
  function onKeydown(event) {
    if (el.confirmOverlay.hidden) return; // modal closed: ignore keys
    if (event.key === "Escape") {
      event.preventDefault();
      settle(false);
      return;
    }
    if (event.key === "Tab") trapTab(event);
  }

  // Keeps Tab focus cycling within the modal's focusable elements.
  function trapTab(event) {
    const focusables = focusableElements();
    if (focusables.length === 0) return;
    const active = typeof document !== "undefined" ? document.activeElement : null;
    const index = focusables.indexOf(active);
    event.preventDefault();
    let next;
    if (index === -1) {
      // Focus is outside the modal (or unknown): re-enter at the start.
      next = focusables[0];
    } else if (event.shiftKey) {
      next = focusables[(index - 1 + focusables.length) % focusables.length];
    } else {
      next = focusables[(index + 1) % focusables.length];
    }
    if (typeof next.focus === "function") next.focus();
  }

  function focusableElements() {
    const nodes = el.confirmOverlay.querySelectorAll(
      "button, [href], input, select, textarea, [tabindex]");
    return Array.prototype.filter.call(nodes, (node) => !node.disabled);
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
