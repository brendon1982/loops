"use strict";

// The subagents dialog's Result view: the run's delivered report —
// the same fields the parent transcript's digest renders
// (ralphman/subagent/digest.py) — or, when the run has no result yet
// (status running, or finished without a report and no error), a
// centered placeholder. The report rides its own always-present view
// so it never crowds the transcript (the Log view) the way it used to
// when it rendered in the shared header area above every view. Each
// report field renders as a labelled block — uppercase micro-heading
// over pre-wrapped value text — the goal dialog's heading + body-text
// pairing, so the report and the Prompt view's brief read alike.
// Extracted per the file-size split discipline (same precedent as
// chat-subagents-header.js): the block is self-contained rendering —
// it owns its elements' hidden flags and produces the report's
// plain-text blocks; the dialog module supplies the elements and
// calls renderResult on run selection / refresh.
//
// Plain browser script (no modules): loaded after chat-subagents.js
// in foot.html / tests/load.js, so its top-level factory declaration
// is visible to chat-subagents.js in the shared scope.
//
// h / setHidden / clear (dom.js) are shared globals.

const SUBAGENT_RESULT_PLACEHOLDER =
  "No result yet — the run is still in progress.";

function createSubagentResultModule() {
  // The dialog's own elements (resolved once; the partial is static).
  const el = {
    result: byId("subagent-result"),
    placeholder: byId("subagent-result-placeholder"),
    report: byId("subagent-result-report"),
  };

  // renderResult is the single writer of what is INSIDE the Result
  // view (the container's own visibility belongs to the dialog's view
  // switch, applyView): the contents are reset, then either the
  // report or the placeholder is shown.
  function resetResult() {
    setHidden(el.placeholder, true);
    setHidden(el.report, true);
    el.placeholder.textContent = "";
    clear(el.report);
  }

  // The Result view shows the run's delivered report, or the centered
  // placeholder when the run has no result yet. The run's error
  // belongs to the Log view (it explains the transcript), so a
  // failed-without-report run also lands on the placeholder here.
  // With no run selected, only the contents show (the container's
  // visibility belongs to applyView).
  function renderResult(run) {
    resetResult();
    if (!run) return;
    const blocks = reportBlocks(run.report);
    if (blocks.length) {
      for (const block of blocks) el.report.appendChild(block);
      setHidden(el.report, false);
    } else {
      el.placeholder.textContent = SUBAGENT_RESULT_PLACEHOLDER;
      setHidden(el.placeholder, false);
    }
  }

  // One labelled block: the uppercase micro-heading above the value,
  // the goal dialog's heading + body-text pairing (chat-subagents.css
  // mirrors .board-goal-heading / .board-goal-body-text). The value
  // pre-wraps, so list lines keep their own line without a leading
  // newline hack.
  function reportBlock(label, value) {
    return h("div", { class: "subagent-report-block" },
      h("div", { class: "subagent-report-heading", text: label }),
      h("div", { class: "subagent-report-value", text: value }));
  }

  // The report payload as labelled blocks, mirroring the digest's
  // field set. Empty fields degrade to nothing; a malformed payload
  // renders no blocks (never a crash).
  function reportBlocks(report) {
    if (!report || typeof report !== "object") return [];
    const blocks = [];
    const summary = String(report.summary || "").trim();
    if (summary) blocks.push(reportBlock("Summary", summary));
    const files = (report.files_touched || [])
      .map((f) => String(f || "")).filter(Boolean);
    if (files.length) {
      blocks.push(reportBlock("Files touched",
        files.map((f) => "- " + f).join("\n")));
    }
    const tests = String(report.test_results || "").trim();
    if (tests) blocks.push(reportBlock("Tests", tests));
    const questions = (report.open_questions || [])
      .map((q) => String(q || "")).filter(Boolean);
    if (questions.length) {
      blocks.push(reportBlock("Open questions",
        questions.map((q) => "- " + q).join("\n")));
    }
    return blocks;
  }

  return { renderResult, resetResult };
}