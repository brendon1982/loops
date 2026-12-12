# Progress

## Goal 53: goal dialog always opens read-only; Edit is explicit — DONE

- `ralphman/static/js/board-goal-dialog.js`:
  - `open()` now sets `state.editingGoal = false` unconditionally (every
    goal opens read-only).
  - New `renderGoalEditButton(card)`: the Edit button is hidden for
    non-backlog columns and reads "Cancel" while the form is open;
    called from `renderGoalEditForm()` and reset in `sync()` when the
    dialog closes.
  - `toggleEdit()` unchanged in shape: cancelling re-renders the fields
    from the cached card, discarding unsaved changes.
  - Save path unchanged: form closes and `shared.refresh()` re-renders
    the read-only view from the updated card.
- `ralphman/tests/board-goal-dialog.test.js`:
  - "opening a backlog goal shows the edit form with its values"
    replaced by "opening a backlog goal shows the read-only view, not
    the edit form" (form hidden, Edit button visible, read-only blocks
    render the values).
  - New test: Edit → form appears populated (title/description/body),
    button reads "Cancel"; Cancel hides the form and discards changes;
    re-Edit restores the values.
  - "re-opening the edit form keeps the full goal body" updated to open
    the form first (dialog now opens read-only).
  - Non-backlog test now also asserts the Edit button is hidden.
  - Save-path tests click Edit before touching the form fields.
- Verification: `node run-all.js` in ralphman/tests → 18/18 files pass;
  full runner `python run_tests.py` → VERDICT: PASS (python 1704 tests,
  js 18 files, 0 failures). No Python files touched.