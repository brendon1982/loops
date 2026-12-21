"use strict";

// The subagents dialog's Log-view header block: the run's error
// (terminal failures) and the delivered report fields — the same
// fields the parent transcript's digest renders
// (ralphman/subagent/digest.py). Extracted from chat-subagents.js
// (file-size split): the block is self-contained rendering — it owns
// its elements' hidden flags and produces the report's plain-text
// blocks; the dialog module supplies the elements and calls
// renderRunHeader on run selection / refresh.
//
// Plain browser script (no modules): loaded after chat-subagents.js
// in foot.html / tests/load.js, so its top-level factory declaration
// is visible to chat-subagents.js in the shared scope.
//
// h / setHidden / clear (dom.js) are shared globals.

function createSubagentRunHeaderModule() {
  // The dialog's own elements (resolved once; the partial is static).
  const el = {
    runHeader: byId("subagent-run-header"),
    error: byId("subagent-run-error"),
    report: byId("subagent-run-report"),
  };

  // resetRunHeader owns the header block's hidden flag; the dialog's
  // view switch never touches it (the Log view shows the block
  // whenever it has content — renderRunHeader is the single writer).
  function resetRunHeader() {
    setHidden(el.runHeader, true);
    el.error.textContent = "";
    clear(el.report);
  }

  // The Log view's header shows the run's error and the delivered
  // report payload. The brief lives on the dialog's Prompt view
  // instead (it dominates the transcript when shown inline). Every
  // block is hidden when absent; the whole header hides when there is
  // nothing to show.
  function renderRunHeader(run) {
    resetRunHeader();
    if (!run) return;
    let shown = false;
    if (run.error) {
      el.error.textContent = run.error;
      setHidden(el.error, false);
      shown = true;
    }
    const blocks = reportBlocks(run.report);
    if (blocks.length) {
      for (const block of blocks) el.report.appendChild(block);
      setHidden(el.report, false);
      shown = true;
    }
    setHidden(el.runHeader, !shown);
  }

  // The report payload as plain-text blocks (label + value lines),
  // mirroring the digest's field set. Empty fields degrade to
  // nothing; a malformed payload renders no blocks (never a crash).
  function reportBlocks(report) {
    if (!report || typeof report !== "object") return [];
    const blocks = [];
    const summary = String(report.summary || "").trim();
    if (summary) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Summary:" }),
        h("span", { class: "subagent-report-value", text: "\n" + summary })));
    }
    const files = (report.files_touched || [])
      .map((f) => String(f || "")).filter(Boolean);
    if (files.length) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Files touched:" }),
        h("span", { class: "subagent-report-value",
          text: "\n" + files.map((f) => "- " + f).join("\n") })));
    }
    const tests = String(report.test_results || "").trim();
    if (tests) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Tests:" }),
        h("span", { class: "subagent-report-value", text: "\n" + tests })));
    }
    const questions = (report.open_questions || [])
      .map((q) => String(q || "")).filter(Boolean);
    if (questions.length) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Open questions:" }),
        h("span", { class: "subagent-report-value",
          text: "\n" + questions.map((q) => "- " + q).join("\n") })));
    }
    return blocks;
  }

  return { renderRunHeader, resetRunHeader };
}