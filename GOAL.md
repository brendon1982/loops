# Goal 15: Features board UI

Refactor the board view into a features-first board: the board is
the centerpiece (full width), columns hold features, goals render
nested inside feature cards, and all detail/edit actions happen in
dialogs. Remove manual creation from the UI (the chat bot is the
only creator).

Depends on: goals 10, 11 (features API + SSE).

## Context — the existing patterns to copy

- `ralphman/static/js/board.js` (815 lines): current five-column
  Kanban with drag-and-drop, SSE-driven re-render, scheduler
  controls. The refactor keeps the SSE/drag machinery but changes
  what is rendered (features instead of cards) and where detail goes
  (dialogs instead of the side pane).
- `ralphman/static/partials/view-board.html`: the current layout
  (board + side detail pane) — restructure to full-width board.
- Dialog pattern: check `ralphman/static/js/confirm.js` and the
  chat view for existing modal/dialog conventions; reuse or extend
  them.
- JS test harness: `ralphman/tests/board.test.js` and
  `run-all.js` — extend for the new rendering.

## What to build

1. **Layout**: full-width board view; remove the side detail pane.
   Columns (backlog/todo/wip/done/failed) hold **feature cards**.

2. **Feature cards**: title, description snippet, status,
   needs-attention indicator, goal count + per-column goal summary
   (e.g. "3 goals: 1 done, 2 todo"), round counter when a pipeline
   has run. Draggable between columns (user moves map to feature
   status/position via the move endpoint; respect the policy from
   goal 11).

3. **Nested goals**: inside each feature card (or on expand), the
   feature's goal cards as a compact list: title, column state,
   failed indicator. Clicking a goal opens the goal dialog.

4. **Dialogs** (the primary interaction model):
   - **Feature dialog**: edit title/description; goal list with
     per-goal actions (open goal dialog, move); pipeline runs and
     proposals (read-only here; rich rendering is goal 16); history.
   - **Goal dialog**: the existing card detail (events, history)
     moved from the side pane into a dialog; edit title/description/
     goal text where allowed (backlog-equivalent states).
   - Dialogs open via click; actions (move, stop, edit) via buttons
     inside dialogs or on cards.

5. **Remove manual creation**: no "new card"/"new feature" buttons
   in the UI. Creation happens through the chat bot only. (Keep the
   API endpoints — they serve the chat tools.)

6. **System controls**: a single **Start work / Stop work** control
   in the board header (settled: one switch for "is the system
   working or not" — queue work via the chat bot, then start work
   when ready). **What it starts/stops under the hood is
   transparent to the UI**: the button drives one system-level
   endpoint that governs both the goal scheduler and the feature
   coordinator; the UI never reasons about which component is
   running. Implementation note: add a system-level start/stop
   endpoint (e.g. `POST /api/system/start`, `POST /api/system/stop`)
   that starts/stops the scheduler and coordinator together; the
   individual scheduler/coordinator endpoints remain available
   underneath for finer control but are not surfaced as separate UI
   switches. Keep the per-feature stop affordance: a feature with a
   running goal loop shows a Stop button (card and/or dialog); drag
   out of `wip` is blocked while a loop is in flight and allowed
   after the stop lands.

7. **Tests**: extend `board.test.js` — feature rendering, nesting,
   dialog open/edit flows, drag-and-drop of features, SSE re-render,
   absence of create buttons.

## Acceptance criteria

- [ ] The board is full-width and features-first; goals are nested.
- [ ] Feature and goal dialogs support reading and editing at both
      levels.
- [ ] Manual creation is gone from the UI; chat-bot creation works
      end-to-end (create feature + goals via chat, see them on the
      board live).
- [ ] JS tests pass; the full test suite passes.
