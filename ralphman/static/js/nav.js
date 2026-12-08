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
      button.classList.toggle("active", button.dataset.view === view);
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

  return { show, active, isActive, wire };
}
