# Goal 53: Goal dialog — always open read-only; Edit is explicit

Currently the goal dialog auto-opens in edit mode for backlog cards
(`open()` sets `state.editingGoal = card.column === "backlog"`), so the
user sees three text boxes and a Save button before clicking anything.
The agreed policy: **every goal opens read-only**, and editing is an
explicit action via the Edit button (backlog cards only — the server
already refuses edits to non-backlog cards with 409, and
`toggleEdit()` already guards on `card.column !== "backlog"`).

## Changes

- `open()` in `ralphman/static/js/board-goal-dialog.js`: set
  `state.editingGoal = false` unconditionally.
- The Edit button stays visible only for backlog cards (hide it for
  other columns, or keep it and let the existing guard no-op — prefer
  hiding it so the UI is honest about what is editable).
- While editing, the button should read "Cancel" (or similar) so the
  toggle is self-explanatory; clicking it closes the form and
  discards unsaved changes. Save remains the only way to commit.
- After a successful save, the form closes (current behaviour) and the
  read-only view refreshes from the updated card.

## Interaction with goals 50 and 51

This goal depends on goal 50 (edit-form bugfix) and goal 51 (labelled
read-only blocks) being complete — the read-only view must be coherent
before it becomes the default. If either is not done, write the blocker
to PROGRESS.md and output `<promise>BLOCKED</promise>`.

## Tests

Update `ralphman/tests/board-goal-dialog.test.js`:

- "opening a backlog goal shows the edit form with its values" must
  change: opening a backlog goal now shows the **read-only** view; the
  edit form is hidden until Edit is clicked.
- Add a test: click Edit on a backlog goal → form appears populated
  (title, description, goal body); click Cancel/Edit again → form
  hides.
- Keep the save-path test working (it may need to click Edit first).
- Run the JS board tests and the full suite (Python + JS via the
  project runner) before completing.
- No new Python file may exceed 500 lines (AGENTS.md).