# Goal 37: One-line description under every settings field — DONE

## Status: complete, verified, committed

## What was done

- Every field in `ralphman/static/partials/view-settings.html` has a
  `<small class="hint">` one-liner directly under its input (22 fields
  across the Goal 36 sections).
- Wording for the tricky fields follows the goal spec, derived from
  `ralphman/settings.py`, `ralph/iteration.py`, and `tools/run_command.py`:
  - Progress steps: "Progress budget: the last N steps of each iteration
    are reserved for updating the progress record (work steps = max steps − this)."
    (matches `ralph/iteration.py`: `work_steps = max(1, max_steps - progress_steps)`).
  - Poll interval: "How often a running command is checked for
    timeout/cancellation."
  - Kill grace timeout: "How long to wait after terminating a command
    before force-killing its process tree."
  - Taskkill timeout: "How long the Windows taskkill call itself may take."
  - Max iterations: "Outer fresh-context iterations of the loop."
  - Max steps: "Model/tool turns allowed per iteration."
  - Chat duplicate stop threshold: "Repeated identical tool calls that
    stop a chat turn."
- `.hint` styled in `ralphman/static/css/forms.css`: muted colour,
  0.75rem, `grid-column: 1 / -1` so the two-column grid is not broken.
- Tests in `ralphman/tests/settings.test.js`:
  - "every field has a one-line hint with non-empty text" — checks all
    22 fields have a `.hint` sibling with non-empty single-line text.
  - "progress steps hint explains the reservation/budget semantics" —
    asserts the hint mentions "budget" and "reserved".

## Verification

- `python run_tests.py --js-only` → 60 passed, 0 failed (12/12 files).
- `python run_tests.py` → all suites PASS (total 151.91s).