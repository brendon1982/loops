"use strict";

// Side navigation: switch between the registered views.

function createNavModule(deps) {
  const { el, onShow } = deps;

  // The known views come from the registration convention (registry.js):
  // a view registered with a viewId is navigable, so adding a view needs
  // no change here. Tests may inject an explicit list via deps.views.
  const VIEWS = deps.views || getViewRegistry()
    .filter((entry) => entry.meta.viewId)
    .map((entry) => entry.name);
  let current = null;

  function show(view) {
    if (!VIEWS.includes(view)) view = "chat";
    const previous = current;
    current = view;
    if (typeof onShow === "function") onShow(view, previous);
    for (const name of VIEWS) {
      el.views[name].toggleAttribute("hidden", name !== view);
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

  // The prototype link is not a view: it opens in a new browser tab and
  // must not touch the active-view machinery (data-open, not data-view).
  const PROTOTYPE_URL = "/prototype/index.html";

  function wire() {
    for (const button of el.navButtons) {
      if (button.dataset.open) {
        button.addEventListener("click", () =>
          window.open(button.dataset.open === "prototype"
            ? PROTOTYPE_URL
            : button.dataset.open, "_blank"));
      } else {
        button.addEventListener("click", () => show(button.dataset.view));
      }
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
