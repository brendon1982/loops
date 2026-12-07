"use strict";

// Side navigation: switch between the goals, feeder, current loop and logs
// views.

function createNavModule(deps) {
  const { el } = deps;

  const VIEWS = ["goals", "feeder", "current-loop", "settings", "logs"];
  let current = "goals";

  function show(view) {
    if (!VIEWS.includes(view)) view = "goals";
    current = view;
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

  function wire() {
    for (const button of el.navButtons) {
      button.addEventListener("click", () => show(button.dataset.view));
    }
  }

  return { show, active, wire };
}
