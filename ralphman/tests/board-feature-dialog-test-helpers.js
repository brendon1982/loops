"use strict";

// Shared setup for the board feature dialog test modules
// (board-feature-dialog.test.js, board-feature-dialog-archive.test.js):
// the boot harness, DOM/fetch handles and the per-boot lookup helpers.
// Extracted from board-feature-dialog.test.js during its split; every
// helper moved verbatim.

const { feature, goal, FEATURES, FEATURE_HISTORY, FEATURE_HISTORY_ATTENTION,
  SYSTEM_STOPPED, SYSTEM_RUNNING, bootBoard } = require("./board-fixtures.js");

// Per-boot handles; setup() captures them so the test bodies keep the
// exact names from the monolith.
let dom, ctx, board, confirmDialog, fetchMock, streamStub;

// Boot the board and return the per-boot handles; each test module
// captures them so the test bodies keep their original names.
function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    bootBoard(routes));
  return { dom, ctx, board, confirmDialog, fetchMock, streamStub };
}

function calls(method, urlPart) {
  return fetchMock.calls.filter((c) => c.method === method
    && String(c.url).includes(urlPart));
}

function featureDiv(column, id) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .find((c) => c.dataset.featureId === id);
}

function goalRow(container, id) {
  return Array.from(container.children).find((c) => c.dataset.goalId === id);
}

// The dialog's own status line (the board-wide #board-message sits under
// the overlay the dialog covers, so it is invisible from an open dialog).
function dialogLine() {
  return dom.getElementById("feature-message");
}

// The toast cards in the host's shadow stack and their texts — the
// assertion surface for the dialog's error toasts.
function toastCards() {
  const host = dom && dom.querySelector("toast-host");
  return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
}

function toastTexts() {
  return Array.prototype.map.call(toastCards(), (card) =>
    card.querySelector(".toast-text").textContent);
}

module.exports = {
  feature, goal, FEATURES, FEATURE_HISTORY, FEATURE_HISTORY_ATTENTION,
  SYSTEM_STOPPED, SYSTEM_RUNNING,
  setup, calls, featureDiv, goalRow, dialogLine, toastCards, toastTexts,
  get dom() { return dom; },
  get board() { return board; },
};
