# Goal 44: Unified history renderer + feature dialog description fixes

Two small coherence fixes across the dialogs, grouped because they
touch the same renderers and markup.

## Part 1 — one history renderer for goals and features

The goal dialog's History tab (`renderHistory` in board.js) renders
date, from → to, reason, **plus exit_status and error**. The feature
dialog's History tab (`buildFeatureHistoryRow`) renders only date,
from → to, reason — dropping exit_status and error even though the
rows carry them (feature history lives in the same `card_history`
table). Unify:

1. Extract a single shared history-row renderer used by both tabs.
2. Both render: formatted date, from → to (with the appropriate column
   label maps — goal columns vs feature statuses), reason, and
   append `· exit_status` and `· error` when present.
3. Keep the existing keyed-render behaviour (`renderList` with row id
   keys) for both.

## Part 2 — feature description surfaced properly

The feature dialog never shows the feature's description outside the
edit form, and the edit form uses a single-line `<input>` for a
description that is often multi-paragraph (the board card truncates it
to 160 chars, which is fine for the card but the dialog should show
the full text).

1. Add a description block to the feature dialog under the title,
   rendered from the feature record (full text, hidden when empty).
   It refreshes with the dialog like the other sections.
2. Change `#feature-edit-description` in
   `ralphman/static/partials/view-board.html` from `<input>` to
   `<textarea>` (rows=4, matching the goal edit form's goal textarea).
3. The board card keeps its 160-char truncation — unchanged.

## Scope

- `ralphman/static/js/board.js`: shared history renderer; feature
  dialog description block; edit-form wiring for the textarea.
- `ralphman/static/partials/view-board.html`: description block
  markup; input → textarea.
- `ralphman/static/css/board.css`: minor styling for the description
  block (preserve whitespace / wrap long lines).

## Explicitly out of scope

- Changes to the goal dialog's tabs (Goals 42–43).
- Surfacing `worktree_path` (deliberately hidden — internal detail).
- Any API changes (the data is already returned).

## Acceptance criteria

- Goal and feature History tabs render identically-shaped rows,
  including exit_status and error when present.
- The feature dialog shows the full description under the title, and
  the edit form uses a multi-line textarea that round-trips the text.
- Board cards are unchanged.