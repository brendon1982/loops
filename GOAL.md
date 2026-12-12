# Goal 51: Goal dialog — labelled read-only blocks for all three card fields

The Goal tab of the goal dialog
(`ralphman/static/js/board-goal-dialog.js`, markup in
`ralphman/static/partials/view-board.html`) currently renders the goal
**body** as an unlabelled text box at the top, while every other block
("Latest progress", "Tags", "Links", "Comments") has a heading. The
card's **description** is not displayed at all, even though it is
editable in the edit form. The result is a tab where the user cannot
tell what the first box is for.

## Required layout

The read-only Goal tab must show **all three card fields**, each with a
heading in the same style as the existing blocks (use the
`board-goal-heading` class, like "Tags" / "Links" / "Comments"):

1. **Title** — the card title (already in the dialog header, but show
   it as a labelled block too, or at minimum ensure the three fields
   below are unambiguous; prefer an explicit labelled block for
   consistency).
2. **Description** — the card description (`card.description`). New
   block. Empty state: a short "No description." message using the
   existing `board-goal-empty` class.
3. **Goal text** — the goal body (`card.goal.body`). Add the missing
   heading (e.g. "Goal text") to the existing `goal-detail-body`
   block. Keep the existing empty state ("No goal breakdown
   recorded.").

Order top to bottom: Title, Description, Goal text, then the existing
blocks (Latest progress, Tags, Links, Comments) unchanged.

## Constraints

- Do not touch the edit form or its wiring (goal 50 covers that).
- Do not touch the Events/History tabs.
- Update `ralphman/tests/board-goal-dialog.test.js`: the existing test
  "opening a goal shows the Goal tab by default with the full body"
  checks `goal-detail-body` text content — keep it passing, and add
  assertions for the new headings (Description block present, Goal
  text heading present).
- Run the JS board tests and the full suite (Python + JS via the
  project runner) before completing.
- No new Python file may exceed 500 lines (AGENTS.md).