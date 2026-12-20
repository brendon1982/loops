"use strict";

// The goal dialog's inline edit form: the floating popover form, the
// Edit/Cancel toggle button, and the popover-registry registration
// that keeps only one board popover open at a time. Extracted from
// board-goal-dialog.js so the dialog shell keeps the open/close
// lifecycle, the tab switcher and the wiring.
//
// Plain browser script (no modules): loaded after board-goal-detail.js
// in foot.html / tests/load.js, so its top-level factory declaration is
// visible to board-goal-dialog.js in the shared scope.
//
// Closure dependencies are explicit (createGoalEditModule(deps)):
//   el      — the goal-dialog entries from board.js's element map.
//   shared  — accessors for the state shared with board.js (at least
//             getSelectedGoal()); the same bundle the dialog shell gets.
//   deps    — the shell's own deps: the edit form reads deps.onEditOpened
//             / deps.onEditClosed (the shared popover registry, owned by
//             board.js) and the shared state object for editingGoal /
//             editCloseToken.
//
// The anchor helper (anchorEditFormToHeader) lives in board-helpers.js;
// everything else is local.

function createGoalEditModule(deps, shellDeps, state) {
  const { el, shared } = deps;

  // The popover registry key this dialog's edit form registers under
  // (board.js owns the registry; the key is shared by both dialogs'
  // edit forms — only one dialog is open at a time).
  const EDIT_POPOVER_KEY = "edit";

  // The Edit button's resting accessible name (the partial seeds it;
  // renderGoalEditButton flips it to "Cancel editing this goal" while
  // the form is open). The button is icon-only, so the title/aria-label
  // pair IS its label.
  const EDIT_LABEL = "Edit this goal";

  function renderGoalEditForm(card) {
    const editable = card.column === "backlog";
    const open = state.editingGoal && editable;
    setHidden(el.goalEditForm, !open);
    // One popover at a time: when the form is open, close any other
    // board popover (an ask-agent menu in any dialog) via the shared
    // registry's close-others callback, and register this form's close
    // entry so the ask-agent menu can close it (board.js wires both;
    // the shared edit key means re-registering replaces the other
    // dialog's entry — only one dialog is open at a time).
    if (open && shellDeps.onEditOpened) {
      const token = {};
      state.editCloseToken = token;
      shellDeps.onEditOpened(EDIT_POPOVER_KEY, () => closeEditPopover(token));
    }
    // The form is a floating popover: anchor it directly against the
    // Edit button while it is open (the helper falls back to the CSS
    // anchor when no layout engine is available).
    if (open) {
      anchorEditFormToHeader(el.goalDialog, el.btnGoalEdit,
        el.goalEditForm);
    }
    el.goalEditTitle.value = card.title || "";
    el.goalEditDescription.value = card.description || "";
    // One field per DB column: the textarea holds only the
    // goal body; the title lives in the Title input. Saving sends the
    // body alone and the server stores it as the goal row's body.
    const goal = card.goal || {};
    el.goalEditGoal.value = goal.body || "";
    renderGoalEditButton(card);
  }

  // The Edit button: icon-only (pencil, painted by board.js) and
  // visible only for backlog cards (the server refuses edits to other
  // columns with 409). While the form is open the tooltip and
  // accessible name flip to "Cancel" so the toggle is
  // self-explanatory.
  function renderGoalEditButton(card) {
    const editable = card.column === "backlog";
    setHidden(el.btnGoalEdit, !editable);
    const label = state.editingGoal
      ? "Cancel editing this goal" : EDIT_LABEL;
    el.btnGoalEdit.title = label;
    el.btnGoalEdit.setAttribute("aria-label", label);
  }

  function toggleEdit() {
    if (!shared.getSelectedGoal()) return;
    // Render from the full card open() fetched (title, description,
    // goal), not the board list card (title/description only): the
    // list card has no goal text, so re-opening the form from it
    // would silently drop the body.
    const card = state.goalDetailCard;
    if (!card || card.column !== "backlog") return;
    state.editingGoal = !state.editingGoal;
    // renderGoalEditForm repopulates the fields from the cached card,
    // so cancelling discards unsaved changes.
    renderGoalEditForm(card);
  }

  // Close the edit popover from the outside: the shared popover
  // registry's close entry (board.js) calls this when another board
  // popover opens, so only one popover is open at a time. It is a no-op
  // while the form is closed (the label reset in sync() owns the
  // closed state).
  function closeEditPopover(token) {
    if (!state.editingGoal) return;
    // Stale-generation guard: the registry's re-registration closes
    // the PREVIOUS close entry while the NEW registration (with a
    // fresh token) is already in flight. A close carrying a token
    // older than the current one must not touch the editing state —
    // the fresh registration owns it from here on.
    if (token && token !== state.editCloseToken) return;
    state.editingGoal = false;
    // Drop the popover registry's close entry: this form just closed
    // through its own close entry (or an ask-agent open), so the
    // registry must not carry a stale one. The token guards the
    // generation: when this close runs re-entrantly inside a
    // re-registration (board.js's registry closes the previous entry
    // while installing the new one), the newer registration's token
    // already replaced this one's, so the stale call is ignored and
    // the fresh handle survives.
    if (shellDeps.onEditClosed) {
      shellDeps.onEditClosed(EDIT_POPOVER_KEY, token || state.editCloseToken);
    }
    const card = state.goalDetailCard;
    if (card) renderGoalEditForm(card);
  }

  return {
    EDIT_LABEL, EDIT_POPOVER_KEY, renderGoalEditForm, renderGoalEditButton,
    toggleEdit, closeEditPopover,
  };
}
