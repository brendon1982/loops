"use strict";

// Shared setup for the board feature dialog test modules
// (board-feature-dialog.test.js, board-feature-dialog-archive.test.js):
// the boot harness, DOM/fetch handles and the per-boot lookup helpers.
// Extracted from board-feature-dialog.test.js during its split; every
// helper moved verbatim.

const { feature, goal, FEATURES, FEATURE_HISTORY, FEATURE_HISTORY_ATTENTION,
  SYSTEM_STOPPED, SYSTEM_RUNNING, bootBoard, toastCards: sharedToastCards,
  toastTexts: sharedToastTexts } = require("./board-fixtures.js");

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

// The dialog's own status line (#feature-message): every message the
// dialog owns lands there.
function dialogLine() {
  return dom.getElementById("feature-message");
}

// The assertion surface for the dialog's error toasts: the shared
// fixtures' readers, bound to this module's current DOM.
function toastCards() {
  return sharedToastCards(dom);
}

function toastTexts() {
  return sharedToastTexts(dom);
}

module.exports = {
  feature, goal, FEATURES, FEATURE_HISTORY, FEATURE_HISTORY_ATTENTION,
  SYSTEM_STOPPED, SYSTEM_RUNNING,
  setup, calls, featureDiv, goalRow, dialogLine, toastCards, toastTexts,
  get dom() { return dom; },
  get board() { return board; },
};
