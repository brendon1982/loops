"use strict";

// The subagents dialog's Log-view error line: the run's terminal
// failure text. The delivered report lives on the Result view
// (chat-subagents-result.js); the brief lives on the Prompt view.
// The error stays on the Log view because it explains the transcript
// the error terminates. Extracted from chat-subagents.js
// (file-size split): the block is self-contained rendering — it owns
// its element's hidden flag; the dialog module supplies the element
// and calls renderRunHeader on run selection / refresh.
//
// Plain browser script (no modules): loaded after chat-subagents.js
// in foot.html / tests/load.js, so its top-level factory declaration
// is visible to chat-subagents.js in the shared scope.
//
// setHidden (dom.js) is a shared global.

function createSubagentRunHeaderModule() {
  // The dialog's own element (resolved once; the partial is static).
  const el = {
    error: byId("subagent-run-error"),
  };

  // resetRunHeader owns the error line's hidden flag; the dialog's
  // view switch never touches it (renderRunHeader is the single
  // writer).
  function resetRunHeader() {
    setHidden(el.error, true);
    el.error.textContent = "";
  }

  // The Log view's error line shows the run's terminal failure text.
  // Every other run state hides it.
  function renderRunHeader(run) {
    resetRunHeader();
    if (run && run.error) {
      el.error.textContent = run.error;
      setHidden(el.error, false);
    }
  }

  return { renderRunHeader, resetRunHeader };
}