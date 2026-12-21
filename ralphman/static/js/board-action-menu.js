"use strict";

// The ask-agent action menu: the "Ask agent…" button's popover on both
// board dialogs. The option lists are rendered from the server's
// declarative maps (GET /api/chats/ask-agent/options, the same map the
// ask-agent endpoint fills from), so there is no duplicated JS copy:
// the menu fetches the maps lazily, caches them, and filters the
// options for the card kind + state the dialog is showing.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardActionMenuModule(deps)):
//   api    — the API client (askAgentOptions() / askAgent(...)).
//   el     — the dialog entries from board.js's element map: the
//            ask-agent trigger button, the dialog backdrop overlay
//            (the inner .board-dialog panel is resolved from it and is
//            the menu's positioned ancestor + append target) and the
//            board message line (errors surface through setMessage).
//            The trigger button lives in the dialog's header cluster
//            at the dialog's bottom-right corner, so the popover
//            floats UPWARD from it.
//   shared — accessors for the state the menu reads when it opens:
//            getCardKind() -> "goal" | "feature",
//            getCardId(), getState() — the open card's column/status.
//   onAsk  — the navigation callback handed the chat id the ask-agent
//            endpoint returned (board.js wires this; navigation to the
//            chat is its own concern).
//   onBeforeOpen — optional callback invoked right before the panel is
//            shown: board.js wires the shared popover registry so an
//            open edit popover (in any dialog) closes first — only one
//            board popover is open at a time.
//   onAfterClose — optional callback invoked after the panel leaves
//            the DOM (close()): board.js wires the registry's
//            deregistration, so a closed menu is never in the
//            registry's active set.
//
// The "ask-question" option collects free text in an inline textarea
// and sends it as the request's optional question_text.

function createBoardActionMenuModule(deps) {
  const { api, el, shared, onAsk, onBeforeOpen, onAfterClose } = deps;

  const state = {
    // The lazily fetched option maps ({ goal: {...}, feature: {...} }),
    // or null until the first open. The maps are declarative and
    // server-owned; caching them keeps one fetch per page load.
    optionMaps: null,
    // The open menu's panel node, or null when closed.
    panel: null,
    // True while an ask request is in flight (buttons disabled).
    busy: false,
  };

  // -- menu rendering -------------------------------------------------------

  function buildMenu(options) {
    const panel = h("div", { class: "board-action-menu popover" });
    panel.appendChild(h("div", {
      class: "board-action-menu-section",
      text: "Ask agent to:",
    }));
    for (const option of options) {
      panel.appendChild(buildOptionRow(panel, option));
    }
    return panel;
  }

  // One option: a label row; for "ask-question" it carries an inline
  // textarea plus an Ask button whose text rides along as question_text.
  function buildOptionRow(panel, option) {
    const row = h("div", { class: "board-action-menu-option" });
    if (option.id !== "ask-question") {
      const button = h("button", {
        class: "board-action-menu-item",
        dataset: { optionId: option.id },
        text: option.label,
        on: { click: () => choose(panel, option.id, "") },
      });
      row.appendChild(button);
      return row;
    }
    const text = h("textarea", {
      class: "board-action-menu-question input-field",
      rows: "3",
      placeholder: "Your question…",
    });
    const ask = h("button", {
      class: "board-action-menu-item",
      text: "Ask",
      on: { click: () => choose(panel, option.id, text.value.trim()) },
    });
    row.appendChild(h("div", { class: "board-action-menu-label",
                               text: option.label }));
    row.appendChild(text);
    row.appendChild(ask);
    return row;
  }

  // -- open / close ---------------------------------------------------------

  async function open() {
    if (state.panel) { close(); return; }
    // One popover at a time: an open edit form (in any dialog) closes
    // before this menu opens. The registry call is board.js's shared
    // exclusivity bookkeeping; without the seam the menu just opens.
    if (onBeforeOpen) onBeforeOpen();
    try {
      if (!state.optionMaps) {
        state.optionMaps = await api.askAgentOptions();
      }
    } catch (err) {
      logClientError("board action menu options", err);
      setMessage(err.message, "error");
      return;
    }
    const cardKind = shared.getCardKind();
    const cardId = shared.getCardId();
    const cardState = shared.getState();
    const options = ((state.optionMaps[cardKind] || {})[cardState]) || [];
    if (!options.length) {
      setMessage("No agent actions available for this card.");
      return;
    }
    const panel = buildMenu(options);
    state.panel = panel;
    // Clicks inside the panel must not bubble to the dialog's own
    // click handler (which treats clicks outside the panel as
    // dismissals).
    panel.addEventListener("click", (event) => event.stopPropagation());
    // The panel is absolutely positioned relative to the inner dialog
    // panel (position: relative), floating downward from the trigger
    // button in the header cluster via positionPanel()'s measured
    // offsets, with a CSS fallback just below the header row. The
    // panel is capped by its max-height when it outgrows the space
    // below the button (see positionPanel). Appending it to the
    // dialog rather than the button cluster keeps the dialog's content
    // from flowing around it.
    const host = positionedHost();
    positionPanel(panel);
    (host || el.dialog).appendChild(panel);
  }

  // Measure the trigger button against the dialog and express the
  // popover's anchor as inline offsets, so it floats directly below
  // the button regardless of where the button sits in the header
  // cluster: the panel's top edge lands 4px below the button's bottom
  // edge (top = buttonBottom - hostTop + gap).
  //
  // Edge case: a tall panel (e.g. the ask-question row) can outgrow
  // the space below the button. Rather than overflowing the viewport,
  // the panel is height-capped (.board-action-menu max-height) and
  // scrolls its own overflow.
  function positionPanel(panel) {
    const host = positionedHost();
    if (!host || !host.style) return;
    // Geometry is optional: environments without a layout engine (the
    // test shim, detached nodes) report no usable rects, and the CSS
    // fallback positioning then seats the panel below the header row.
    if (!host.getBoundingClientRect || !el.btnAskAgent.getBoundingClientRect)
      return;
    const buttonRect = el.btnAskAgent.getBoundingClientRect();
    const hostRect = host.getBoundingClientRect();
    if (!buttonRect || !hostRect) return;
    panel.style.left = (buttonRect.left - hostRect.left) + "px";
    panel.style.top = (buttonRect.bottom - hostRect.top + 4) + "px";
  }

  // The positioned ancestor for the popover: the inner .board-dialog
  // panel inside the fixed backdrop overlay (el.dialog). Falls back to
  // the overlay itself when the inner panel cannot be resolved.
  function positionedHost() {
    if (!el.dialog) return null;
    const inner = el.dialog.querySelectorAll(".board-dialog");
    return (inner && inner.length) ? inner[0] : el.dialog;
  }

    // Close the popover and clear every transient piece of state: the
  // panel leaves the DOM, the in-flight flag resets (a request that
  // finishes after the dialog closed must not leave the next open with
  // disabled buttons), and no panel reference survives. The dialog
  // close paths call this so a reopened dialog always shows a closed
  // menu. Calling it while closed is a no-op.
  function close() {
    state.busy = false;
    if (!state.panel) return;
    const panel = state.panel;
    state.panel = null;
    if (panel.parentNode) panel.parentNode.removeChild(panel);
    // Registry bookkeeping (board.js wires it): a closed menu must
    // leave the active set so the registry's close entries stay
    // truthful.
    if (onAfterClose) onAfterClose();
  }


  // -- choose an option ------------------------------------------------------

  async function choose(panel, optionId, questionText) {
    if (state.busy) return;
    const cardKind = shared.getCardKind();
    const cardId = shared.getCardId();
    state.busy = true;
    for (const button of panel.querySelectorAll("button")) {
      button.disabled = true;
    }
    try {
      const result = await api.askAgent(cardId, cardKind, optionId,
        questionText);
      close();
      if (onAsk) onAsk(result.chat_id);
    } catch (err) {
      logClientError("board action menu ask", err);
      setMessage(err.message, "error");
    } finally {
      state.busy = false;
    }
  }

  function wire() {
    el.btnAskAgent.addEventListener("click", open);
    // Closing the dialog closes the menu with it (backdrop click, or
    // the dialog module's close action while the menu is open).
    el.dialog.addEventListener("click", (event) => {
      if (event.target === el.dialog) close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  return { open, close, wire };
}
