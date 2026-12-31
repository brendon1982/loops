"use strict";

// <toast-host> — the app-wide toast notification host. A floating card
// stack anchored to the viewport corner (bottom-right) that never
// affects page layout: the host element is a zero-size box and the
// stack inside its shadow DOM is position:fixed.
//
// Public API — a global function every module can call:
//
//   toast(text, severity)
//
// severity is one of "info" (default), "success", "warning", "error".
// info/success toasts fade out and remove themselves after
// TOAST_LIFETIME_MS; warning/error toasts persist until dismissed with
// their close button. Multiple toasts stack, oldest furthest from the
// corner; a new toast never displaces one already in flight.
//
// Accessibility: the stack is role="status" with aria-live="polite" —
// deliberate: a single polite region means assistive tech reads toasts
// in order after the current utterance, and errors are announced too.
// "assertive" was considered for errors but rejected: it would
// interrupt whatever the user is doing mid-sentence, and every toast
// here is transient and non-blocking (nothing requires immediate
// action), so interrupting is the wrong weight.
//
// Timer seam: the auto-dismiss delay goes through this._schedule (the
// scheduleScroll deferral-seam convention from chat.js). Production
// uses window.setTimeout; tests install a synchronous shim via the
// window._toastScheduler hook. The hook is consulted when a toast is
// shown (not at construction), so a test can build the DOM first and
// install the shim afterwards without waiting on a real timer.
//
// Styling: the element's styles live in its shadow DOM (the confirm.js
// precedent — shadow isolation means page styles do not apply), so the
// shared colour variables are re-expressed there. Severity colours
// mirror the .status-line.error/.warning modifiers in components.css
// (--danger / --warn); success uses --ok. The toast stack sits at
// z-index 110, above the confirm modal's 100: a toast may fire from a
// dialog context.
//
// Error-surfacing policy: failures reach the user as error toasts;
// inline .status-line elements are per-surface secondary channels
// (dialog lines, settings/workspaces form lines), never the sole
// channel for a user-actionable failure. Success/info outcomes use
// info/success toasts or the surface's line where it doubles as quiet
// feedback. Full rules: docs/error-surfacing.md.

// Auto-dismiss delay for the transient severities (info/success).
const TOAST_LIFETIME_MS = 4000;

// Severity vocabulary. An unknown severity is normalized to "info"
// (a transient toast beats an unstyled permanent one for a typo).
const TOAST_SEVERITIES = ["info", "success", "warning", "error"];

// The transient severities: they auto-dismiss, the rest persist.
function toastIsTransient(severity) {
  return severity === "info" || severity === "success";
}

// The cap on PERSISTENT (warning/error) toasts in the stack. A new
// persistent toast beyond the cap drops the OLDEST persistent card
// immediately — no fade for the dropped one: it exists to keep the
// stack bounded, and a fading placeholder would keep occupying the
// corner it is supposed to free.
const PERSISTENT_TOAST_MAX = 4;

const TOAST_HOST_TEMPLATE = `
<style>
  /* The host is a plain zero-size box; the stack inside it is fixed to
     the viewport, so the element itself never affects page layout. */
  :host { display: block; width: 0; height: 0; }

  /* Native buttons inside shadow DOM lose the page's button resets;
     re-express the minimal look here (confirm.js precedent). */
  button { font: inherit; }

  .toast-stack {
    position: fixed;
    right: 1rem;
    bottom: 1rem;
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    max-width: min(22rem, calc(100vw - 2rem));
    /* Above the confirm modal (100) and the board dialogs (95): a
       toast may fire from a dialog context. */
    z-index: 110;
  }

  .toast {
    display: flex;
    align-items: flex-start;
    gap: 0.5rem;
    background: var(--panel);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: 8px;
    padding: 0.6rem 0.75rem;
    color: var(--text);
    font-size: 0.85rem;
    line-height: 1.45;
    box-shadow: 0 6px 24px rgba(0, 0, 0, 0.35);
  }

  /* Severity modifiers: the colour language mirrors the
     .status-line.error/.warning modifiers (components.css). */
  .toast.success { border-left-color: var(--ok); }
  .toast.warning { border-left-color: var(--warn); }
  .toast.error { border-left-color: var(--danger); }

  /* Fade-out for transient toasts. The class is set for the removal
     delay; the fake DOM ignores CSS, so tests assert on the class. */
  .toast.fading { opacity: 0; transition: opacity 0.3s ease; }

  .toast-text { flex: 1; min-width: 0; white-space: pre-line; }

  .toast-close {
    flex: none;
    background: none;
    border: none;
    color: var(--muted);
    cursor: pointer;
    font-size: 1rem;
    line-height: 1;
    padding: 0 0.1rem;
  }

  .toast-close:hover { color: var(--text); }
</style>
<div class="toast-stack" role="status" aria-live="polite"></div>
`;

class ToastHostElement extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    // Static, trusted markup (no user data interpolated); dom.js is
    // loaded before this file, so setTemplate is available here.
    setTemplate(root, TOAST_HOST_TEMPLATE);
    this._stack = root.querySelector(".toast-stack");
  }

  // Timer seam (scheduleScroll convention): window._toastScheduler is
  // the test hook — a synchronous shim the tests install; production
  // falls through to window.setTimeout. Resolved per toast, not at
  // construction, so a test may build the DOM before installing the
  // shim (the element upgrades during buildDom).
  _resolveSchedule() {
    const win = typeof window !== "undefined" ? window : null;
    if (win && typeof win._toastScheduler === "function") {
      return { schedule: win._toastScheduler,
               cancel: (typeof win._toastCanceller === "function"
                 ? win._toastCanceller : () => {}) };
    }
    return { schedule: (fn, ms) => (win && typeof win.setTimeout === "function"
        ? win.setTimeout(fn, ms) : setTimeout(fn, ms)),
             cancel: (id) => (win && typeof win.clearTimeout === "function"
        ? win.clearTimeout(id) : clearTimeout(id)) };
  }

  // Show one toast. `text` is written as a text node (never parsed), so
  // user content cannot inject markup. Returns the toast card so tests
  // can drive its close button.
  show(text, severity) {
    const sev = TOAST_SEVERITIES.includes(severity) ? severity : "info";
    const card = h("div", { class: "toast " + sev });
    card.appendChild(h("span", { class: "toast-text", text: String(text) }));
    let timer = null;
    if (!toastIsTransient(sev)) {
      // Persistent severity: a close button (aria-label + title per the
      // icon-only-button convention) dismisses it.
      const close = h("button", {
        class: "toast-close",
        type: "button",
        title: "Dismiss",
        text: "\u00d7",
        on: { click: () => this._remove(card, timer) },
      });
      // h() sets unknown keys as properties; the accessible name goes
      // on as an attribute so both the real DOM and the fake DOM see it
      // (the board-goal-detail.js precedent).
      close.setAttribute("aria-label", "Dismiss notification");
      card.appendChild(close);
    } else {
      // Transient severity: fade out, then remove. The removal timer is
      // tracked so a manual dismissal cancels the pending one.
      const seam = this._resolveSchedule();
      timer = seam.schedule(() => this._fade(card), TOAST_LIFETIME_MS);
    }
    this._stack.appendChild(card);
    if (!toastIsTransient(sev)) this._enforcePersistentCap();
    return card;
  }

  // Drops the oldest persistent card while the stack holds more than
  // PERSISTENT_TOAST_MAX of them (called after appending a persistent
  // toast). Transient cards are skipped: they self-clear, so the cap
  // counts only the ones that would otherwise pile up. The dropped
  // card is removed immediately (no fade) — see the constant's comment.
  _enforcePersistentCap() {
    const persistent = [];
    // `children` is an HTMLCollection in a browser: iterable by
    // explicit index but NOT by for-of (no Symbol.iterator), so copy
    // it into an array first.
    for (const child of [...this._stack.children]) {
      if (child.hasClass("warning") || child.hasClass("error")) {
        persistent.push(child);
      }
    }
    while (persistent.length > PERSISTENT_TOAST_MAX) {
      this._remove(persistent.shift(), null);
    }
  }

  // Marks a transient toast for fade-out; the actual removal lands one
  // fade-delay later so the CSS transition is observable.
  _fade(card) {
    card.classList.add("fading");
    this._resolveSchedule().schedule(() => this._remove(card, null), 300);
  }

  // Removes a toast card. Cancels its pending fade timer first so a
  // dismissed-in-flight toast cannot be removed twice (the second
  // removeChild would throw).
  _remove(card, timer) {
    if (timer !== null && timer !== undefined) {
      this._resolveSchedule().cancel(timer);
    }
    if (card.parentNode) card.parentNode.removeChild(card);
  }
}

if (typeof customElements !== "undefined" && typeof customElements.define === "function") {
  customElements.define("toast-host", ToastHostElement);
}

// The global entry point: resolve the mounted host and show the toast.
// Returns the host when it is missing (nothing mounted) so callers
// cannot crash on a toast fired before boot; the toast is simply lost.
function toast(text, severity) {
  if (typeof document === "undefined" || !document ||
      typeof document.querySelector !== "function") return null;
  const host = document.querySelector("toast-host");
  if (!host || typeof host.show !== "function") return null;
  host.show(text, severity);
  return host;
}

// Test hook: the vm-based test harness has no customElements registry
// upgrade path for tags the test did not mount, so it instantiates the
// element class directly via this factory (confirm.js precedent).
function createToastHostElement() {
  return new ToastHostElement();
}