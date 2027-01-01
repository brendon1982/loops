"use strict";

// The Logs run list's row rendering: the two-line item builder and the
// run folder-name helpers, extracted from runs.js (the chat-list.js
// split precedent). Factory style (like the other view modules):
// createRunsListItemsModule(deps) returns the builders; runs.js
// constructs it once and calls into it.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   state   — the runs module's state object, passed by reference;
//             state.selectedRun drives the item highlight. The field
//             is NOT duplicated here.
//   openRun — the runs module's item action: the item button opens the
//             run, reading the id from the node's dataset so a reused
//             item keeps working across keyed re-renders.
//
// h and the keyed renderList live in dom.js (loaded before this file).

function createRunsListItemsModule(deps) {
  const { state, openRun } = deps;

  // One run list item: the two-line item button (the shared
  // .item-stack column, chat-list pattern) — line 1 is the formatted
  // timestamp, line 2 the right-aligned muted subtext: the run ID
  // (when the folder carries one) joined to the iteration count by
  // " · " (a legacy folder shows only the count). Built once per run
  // id; later renders call `update` to mutate the node in place.
  function buildRunItem(run) {
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const name = h("span", { class: "run-name" });
    const runId = h("span", { class: "run-suffix" });
    const sep = h("span", { text: " · " });
    const meta = h("span", { class: "meta" });
    const subtext = h("span", { class: "item-subtext" }, runId, sep, meta);
    const stack = h("span", { class: "item-stack" }, name, subtext);
    const button = h("button", {
      type: "button",
      class: "item-button",
      on: { click: () => openRun(li.dataset.runId) },
    }, stack);
    // Stamp the keyed-render bookkeeping on the node: chunk-appended
    // rows bypass renderList, but a later re-render (refresh, selecting
    // a run) must still recognize them by key and reuse them.
    const li = h("li", { dataset: { runId: run.id } }, button);
    li._domKey = String(run.id);
    li._domUpdate = update;

    function update(next) {
      li.classList.toggle("selected", next.id === state.selectedRun);
      const parts = splitRunFolderName(next.id);
      name.textContent = formatRunId(parts.timestamp);
      // Legacy folders carry no run id: the span stays empty (invisible)
      // and the separator goes with it — line 2 is just the count.
      runId.textContent = parts.runId ? parts.runId : "";
      sep.hidden = !parts.runId;
      const count = next.iterations.length;
      meta.textContent = count + (count === 1 ? " iteration" : " iterations");
    }

    update(run);
    li._domData = run;
    return { key: run.id, node: li, update };
  }

  // Split an exported run folder name into its timestamp prefix and its
  // run_id suffix, joined by "--" (mirrors the exporter's
  // RUN_FOLDER_SEPARATOR in the ralphman/log_exporter package). Legacy folders
  // exported before run identity existed carry no suffix: runId is
  // then the empty string (omitted from the render, never a
  // placeholder). The suffix is the FIRST "--"-separated segment: the
  // timestamp prefix never contains "--", so the split is unambiguous.
  function splitRunFolderName(id) {
    const idx = id.indexOf("--");
    if (idx < 0) return { timestamp: id, runId: "" };
    return {
      timestamp: id.slice(0, idx),
      runId: id.slice(idx + 2).split("--")[0],
    };
  }

  function formatRunId(id) {
    // 20261207-181619-848154 -> 2026-12-07 18:16:19
    const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/.exec(id);
    if (!m) return id;
    return m[1] + "-" + m[2] + "-" + m[3] + " " + m[4] + ":" + m[5] + ":" + m[6];
  }

  return { buildRunItem, splitRunFolderName, formatRunId };
}
