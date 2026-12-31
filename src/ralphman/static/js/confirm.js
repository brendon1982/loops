"use strict";

// In-app confirmation dialogue as a native custom element.
// Replaces the browser's blocking confirm() dialog with a modal rendered
// inside the page, so the user stays in the app when confirming
// destructive actions (e.g. deleting a chat or a goal).
//
// The element owns its markup and styles via shadow DOM. Its public API
// is a single method:
//
//   ask(message, options) -> Promise<boolean>
//
// `options.confirmLabel` customises the confirm button (default
// "Delete"). Resolves true when confirmed, false when cancelled. A new
// ask() while one is pending cancels the previous one (resolves it
// false).

const CONFIRM_DIALOG_TEMPLATE = `
<style>
  /* The host is a plain zero-size box; the overlay inside it is fixed to
     the viewport, so the element itself never affects page layout. */
  :host { display: block; }

  /* The native hidden attribute must win over the overlay's explicit
     display declaration, so !important is required. */
  [hidden] { display: none !important; }

  .modal-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 100;
  }

  .modal {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 1.25rem;
    min-width: 320px;
    max-width: 480px;
    box-shadow: 0 8px 30px rgba(0, 0, 0, 0.4);
  }

  .modal-message {
    margin: 0 0 1rem;
    white-space: pre-line;
    line-height: 1.5;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }

  /* Shadow DOM isolates the element from the page's button styles, so
     the shared button look is re-expressed here. */
  button {
    background: var(--accent);
    color: #fff;
    border: none;
    border-radius: 6px;
    padding: 0.4rem 0.8rem;
    cursor: pointer;
    font-size: 0.85rem;
  }

  button:hover { filter: brightness(1.1); }
  button.danger { background: var(--danger); }
</style>
<div class="modal-overlay" hidden>
  <div class="modal" role="dialog" aria-modal="true"
       aria-labelledby="confirm-message">
    <p id="confirm-message" class="modal-message"></p>
    <div class="modal-actions">
      <button class="modal-cancel">Cancel</button>
      <button class="modal-ok danger">Delete</button>
    </div>
  </div>
</div>
`;

class ConfirmDialogElement extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    // Static, trusted markup (no user data interpolated); dom.js is
    // loaded before this file, so setTemplate is available here.
    setTemplate(root, CONFIRM_DIALOG_TEMPLATE);
    this._overlay = root.querySelector(".modal-overlay");
    this._message = root.getElementById("confirm-message");
    this._ok = root.querySelector(".modal-ok");
    this._cancel = root.querySelector(".modal-cancel");
    this._pending = null; // { resolve } of the awaiting caller
    this._opener = null;  // element that had focus when the modal opened
    this._ok.addEventListener("click", () => this._settle(true));
    this._cancel.addEventListener("click", () => this._settle(false));
    // Clicking the backdrop (not the modal itself) cancels.
    this._overlay.addEventListener("click", (event) => {
      if (event.target === this._overlay) this._settle(false);
    });
    // Key events are handled solely on the document (registered by ask()
    // when the modal opens). Keydowns from focused elements inside the
    // shadow root bubble up through the overlay and the host and retarget
    // at the document, so one document listener receives every keydown
    // exactly once. _onKeydown ignores events while the modal is closed.
  }

  // Ask the user to confirm an action. Resolves true when confirmed,
  // false when cancelled. Only one dialogue can be open at a time; a new
  // request while one is pending cancels the previous one.
  ask(message, options) {
    options = options || {};
    if (this._pending) this._settle(false);
    // Remember the element that opened the dialogue so focus can be
    // returned to it when the modal closes.
    const active = typeof document !== "undefined" ? document.activeElement : null;
    this._opener = active && typeof active.focus === "function" ? active : null;
    this._message.textContent = message;
    this._ok.textContent = options.confirmLabel || "Delete";
    this._overlay.hidden = false;
    // Catch keydowns from the page behind the modal (they bubble to the
    // document, not to the host). Registered once; _onKeydown is a no-op
    // while the modal is closed.
    if (!this._docKeydown && typeof document !== "undefined" && document &&
        typeof document.addEventListener === "function") {
      this._docKeydown = (event) => this._onKeydown(event);
      document.addEventListener("keydown", this._docKeydown);
    }
    // Move focus into the modal so keyboard users land on the action.
    if (typeof this._ok.focus === "function") this._ok.focus();
    return new Promise((resolve) => {
      this._pending = { resolve };
    });
  }

  // Escape cancels the dialogue (same as clicking Cancel). Tab / Shift+Tab
  // are trapped inside the modal so focus cannot reach the page behind it.
  _onKeydown(event) {
    if (this._overlay.hidden) return; // modal closed: ignore keys
    if (event.key === "Escape") {
      event.preventDefault();
      this._settle(false);
      return;
    }
    if (event.key === "Tab") this._trapTab(event);
  }

  // Keeps Tab focus cycling within the modal's focusable elements.
  _trapTab(event) {
    const focusables = this._focusableElements();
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

  _focusableElements() {
    // The focusable elements of the modal are its buttons; the selector
    // form is kept so the intent ("all focusable elements") is explicit.
    const nodes = this._overlay.querySelectorAll("button");
    return Array.prototype.filter.call(nodes, (node) => !node.disabled);
  }

  _settle(result) {
    this._overlay.hidden = true;
    const caller = this._pending;
    this._pending = null;
    // Return focus to whatever opened the dialogue, if we still know it.
    const restore = this._opener;
    this._opener = null;
    if (restore && typeof restore.focus === "function") restore.focus();
    if (caller) caller.resolve(result);
  }
}

if (typeof customElements !== "undefined" && typeof customElements.define === "function") {
  customElements.define("confirm-dialog", ConfirmDialogElement);
}

// Test hook: the vm-based test harness has no customElements registry, so
// it instantiates the element class directly via this factory.
function createConfirmElement() {
  return new ConfirmDialogElement();
}