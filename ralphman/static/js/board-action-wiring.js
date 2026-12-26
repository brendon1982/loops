"use strict";

// The board shell's ask-agent menu + popover-registry wiring, extracted
// from board.js: the one-popover-at-a-time bookkeeping (the ask-agent
// menus and the dialogs' inline edit forms share one registry) and the
// feature/goal action-menu instances that register in it. The card-kind
// and state accessors are explicit closure deps, so the shell keeps
// ownership of the selection and the navigation callback.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardActionWiringModule(deps)):
//   el         — the board.js element map (the dialogs' ask-agent
//                buttons, cluster wrappers and dialog containers).
//   state      — the board.js state object (selectedFeature,
//                selectedGoal), read by reference.
//   api        — the API client the action menus post through.
//   findFeature  — (id) => feature|null: the shell's live-column lookup.
//   findGoalCard — (id) => card|null: the shell's goal lookup.
//   openChatForCard — the shell's ask-agent navigation callback.
//
// Returns the popover registry, the edit-form open/close seam and the
// two menu instances, consumed by board.js's dialog constructions.

function createBoardActionWiringModule(deps) {
  const { el, state, api, findFeature, findGoalCard, openChatForCard } = deps;

  // One popover at a time across the board: the popovers (each
  // dialog's ask-agent menu and inline edit form) register here, and
  // opening one closes any other open popover first (board-helpers.js
  // owns the registry factory). The menu instances pass their key at
  // open time via onBeforeOpen; the dialogs register their edit form
  // (under the shared "edit" key — only one dialog is open at a time,
  // so re-registering replaces the other dialog's close entry) when
  // their edit form opens via onEditOpened.
  const popoverRegistry = createBoardPopoverRegistry();
  // Deregistration handles for the menu instances: each menu registers
  // itself in the registry on open (onBeforeOpen) and hands its close
  // entry back here; onAfterClose (fired by close()) calls it so the
  // registry never carries a closed menu. Identity-guarded by the
  // registry, so a stale handle is a no-op.
  const menuClose = {};
  // Deregistration handle + generation token for the dialogs' edit
  // form: the dialog hands the form's close closure in via onEditOpened
  // (keyed — both dialogs share the edit key). Each open takes a fresh
  // token; onEditClosed only clears the handle when it still belongs
  // to the caller's generation. Without the token, a close re-entering
  // during a re-registration (the previous close closure runs inside
  // register() and re-renders the dialog) would clear — or worse,
  // re-run — the NEW handle the re-registering call is about to store.
  // The registry's own identity guard makes a stale handle a no-op,
  // but the token is what keeps the generation bookkeeping correct.
  let editClose = null;
  let editToken = null;
  const onEditOpened = (key, closeFn) => {
    editToken = {};
    editClose = popoverRegistry.register(key, closeFn);
    // One popover at a time: registering replaces any prior edit-form
    // entry, and closing any other open popover (an ask-agent menu in
    // any dialog) enforces the exclusivity when edit opens.
    popoverRegistry.closeOthers(key);
  };
  const onEditClosed = (key, token) => {
    if (token && token !== editToken) return;
    if (editClose) editClose();
    editClose = null;
  };

  const featureActionMenu = createBoardActionMenuModule({
    api,
    el: {
      btnAskAgent: el.btnFeatureAskAgent,
      btnCluster: el.featureDialogCluster,
      dialog: el.featureDialog,
    },
    onBeforeOpen: () => {
      menuClose["feature-ask"] = popoverRegistry.register(
        "feature-ask", () => featureActionMenu.close());
      popoverRegistry.closeOthers("feature-ask");
    },
    onAfterClose: () => {
      if (menuClose["feature-ask"]) menuClose["feature-ask"]();
    },
    shared: {
      getCardKind: () => "feature",
      getCardId: () => state.selectedFeature,
      getState: () => {
        const feature = findFeature(state.selectedFeature);
        return feature ? feature.status : null;
      },
    },
    onAsk: openChatForCard,
  });

  const goalActionMenu = createBoardActionMenuModule({
    api,
    el: {
      btnAskAgent: el.btnGoalAskAgent,
      btnCluster: el.goalDialogCluster,
      dialog: el.goalDialog,
    },
    onBeforeOpen: () => {
      menuClose["goal-ask"] = popoverRegistry.register(
        "goal-ask", () => goalActionMenu.close());
      popoverRegistry.closeOthers("goal-ask");
    },
    onAfterClose: () => {
      if (menuClose["goal-ask"]) menuClose["goal-ask"]();
    },
    shared: {
      getCardKind: () => "goal",
      getCardId: () => state.selectedGoal,
      getState: () => {
        const card = findGoalCard(state.selectedGoal);
        return card ? card.column : null;
      },
    },
    onAsk: openChatForCard,
  });

  return { popoverRegistry, onEditOpened, onEditClosed,
           featureActionMenu, goalActionMenu };
}