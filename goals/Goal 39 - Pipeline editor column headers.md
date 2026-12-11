# Goal 39: Column headers for the review pipeline editor

The review pipeline editor (`#pipeline-steps`, built by
`buildPipelineRow` in `ralphman/static/js/settings.js`) renders rows of
unlabelled inputs: name, system prompt textarea, model, maxIterations,
maxSteps, then Up/Down/Remove buttons. A new user cannot tell which
input is which.

## Scope

1. Add a header row above `#pipeline-steps` labelling the columns:
   Name / System prompt / Model / Max iterations / Max steps (the
   action buttons need no header).
2. Implement it so headers align with the actual row layout: either a
   CSS grid shared by the header row and `.pipeline-step` rows, or
   per-row `aria-label`/placeholder text as a fallback. Prefer the grid
   approach; keep the Up/Down/Remove buttons in a trailing action
   column.
3. Keep the existing row behaviour unchanged: input events update
   `state.pipeline`, Up/Down reorder, Remove deletes, Add step appends.
4. Style in `ralphman/static/css/forms.css` alongside the existing
   `.pipeline-step` rules.

## Explicitly out of scope

- Changing the pipeline data model, validation, or API.
- The section grouping of the rest of the settings form (Goal 36) —
  this goal only touches the pipeline editor area.
- Default-value markers on pipeline rows (Goal 38 covers the section-
  level marker).

## Tests

- Update `ralphman/tests/settings.test.js`: the header row renders
  with the five column labels; adding/removing/reordering steps still
  works and rows stay aligned with the headers.
- Manual smoke test: add a step, confirm each input is identifiable
  and the layout holds at narrow widths.
- Run the full suite (`python run_tests.py`) — all suites must pass.