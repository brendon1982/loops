"use strict";

// Side navigation: switch between the goals, feeder, current loop and logs
// views.

function createNavModule(deps) {
  const { el, onShow } = deps;

  const VIEWS = ["goals", "chat", "feeder", "current-loop", "settings", "logs"];
  let current = null;

  function show(view) {
    if (!VIEWS.includes(view)) view = "goals";
    const previous = current;
    current = view;
    if (typeof onShow === "function") onShow(view, previous);
    for (const name of VIEWS) {
      el.views[name].classList.toggle("hidden", name !== view);
    }
    for (const button of el.navButtons) {
      const isActive = button.dataset.view === view;
      button.classList.toggle("active", isActive);
      if (isActive) {
        button.setAttribute("aria-current", "page");
      } else {
        button.removeAttribute("aria-current");
      }
    }
    // Expose the active view in the DOM and in the URL so it is visible to
    // agents and deep-linkable.
    if (typeof document !== "undefined" && document.body) {
      document.body.setAttribute("data-active-view", view);
    }
    if (typeof location !== "undefined") {
      location.hash = view;
    }
  }

  function active() {
    return current;
  }

  // True when the given view is the currently shown one.
  function isActive(view) {
    return current === view;
  }

  function wire() {
    for (const button of el.navButtons) {
      button.addEventListener("click", () => show(button.dataset.view));
    }
  }

  // The view named by the current URL hash, or null when the hash is empty
  // or does not match a known view.
  function viewFromHash() {
    if (typeof location === "undefined" || !location.hash) return null;
    const name = location.hash.replace(/^#/, "");
    return VIEWS.includes(name) ? name : null;
  }

  return { show, active, isActive, wire, viewFromHash };
}
