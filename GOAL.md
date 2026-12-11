# Goal: Board keyed rendering — stop rebuilding every card on every event

`board.js` (~1,500 lines) renders the features-first board: five
columns of feature cards, each with a nested goal list, plus the
feature dialog (goals / pipeline / history tabs) and the goal dialog.
Every render is a full wipe-and-rebuild: `renderBoard()` does
`list.innerHTML = ""` and recreates every card, and `refresh()` —
which calls `renderBoard()` — is triggered by **every SSE event on the
board channel** (the server-authoritative reconciliation design). The
result: during an active scheduler run, every card in every column is
destroyed and recreated on every event, discarding scroll position,
hover state, and any in-flight drag, and churning the DOM for no
visible benefit.

The previous goal added `dom.js` with a keyed `renderList()`. This
goal migrates the board's list renders to it so node identity is
preserved across re-renders.

## What to build

1. **Migrate `renderBoard()`** (and the nested goal list inside each
   feature card, built by `buildGoalRow`) to `renderList()` keyed by
   feature id / goal id. Use the `buildItem` → `{ key, node, update }`
   contract from `dom.js`: existing cards are updated in place (title,
   description snippet, needs-attention indicator, goal count, round
   counter, nested goal rows, Stop-button visibility), new cards are
   built, removed cards are dropped.

2. **Migrate the feature dialog's lists** where they follow the same
   pattern and it is cheap: the goal list (`el.featureGoals`), the
   pipeline runs/steps (`el.featurePipeline`), and the history rows
   (`el.featureHistory`). Key by goal id / run id / step id / history
   row id respectively. If any of these turns out to be entangled
   with in-place SSE reconciliation (`onPipelineEvent` already
   reconciles pipeline events in place when the dialog is open), leave
   that one alone and note it in the goal's completion comment — do
   not force it.

3. **Do NOT change the trigger.** `refresh()` stays as it is: every
   board SSE event refetches and re-renders. Keyed rendering alone
   removes the DOM-thrash cost; changing the reconciliation design
   (handling `feature_created`/`feature_updated`/etc. incrementally
   from the SSE payloads instead of refetching) is a separate, later
   change and is explicitly out of scope here.

4. **Do NOT touch the event threads.** The goal dialog's events
   (`el.goalEvents`) and history use seq-dedupe append logic
   (`appendEvent`) with full rebuilds only on open/reconnect — that is
   correct for those and stays as it is.

5. **Tests.** Extend `ralphman/tests/board.test.js` (it already
   renders features/goals against the fake DOM): assert that after a
   re-render triggered by an SSE event, an existing feature card's DOM
   node is the *same object* as before (identity preserved), that a
   moved feature appears in the new column and not the old, and that
   a deleted feature's node is gone. **You are explicitly allowed and
   expected to extend `harness.js`** if the fake DOM lacks a behaviour
   these tests need (e.g. node identity across reordering); keep
   harness changes minimal and in its existing style.

## Constraints

- No behaviour change for users: same cards, same labels, same drag
  behaviour, same dialog contents. The only observable difference is
  that nodes survive re-renders.
- No change to the SSE reconciliation design (see "do NOT change the
  trigger" above).
- `board.js` may grow or shrink in line count; do not split the file
  in this goal (a later goal will).
- The JS suite must pass, including the new board tests.

## Definition of done

- `renderBoard()` and the nested goal list use `renderList()` with
  stable keys; no `innerHTML = ""` remains in the board-column render
  path.
- Feature-dialog lists migrated where cheap (or explicitly noted as
  left alone, with the reason).
- New tests in `board.test.js` prove node identity across re-render
  and correct add/move/remove.
- Full test suite passes (`python run_tests.py`).
