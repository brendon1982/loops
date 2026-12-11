# Progress

## Goal 36: Group the settings form into labelled sections — DONE

- Restructured `ralphman/static/partials/view-settings.html` into 8 labelled
  `<section class="settings-section">` blocks in the required order:
  1. Model & API (Model, Base URL, Max tokens)
  2. Loop budget (Max iterations, Max steps, Interval, Verbose)
  3. Loop progress record (Progress steps, Progress prompt limit)
  4. Loop prompt (own section; 10-row textarea no longer dominates budget)
  5. Tool limits (former "Tool safety limits" + "Board tools" merged:
     Command timeout, Max output, Max write size, Max edit hunks,
     Board query limit, Board search limit)
  6. Command tool execution (former "Process control": Poll interval,
     Kill grace timeout, Taskkill timeout)
  7. Chat (Chat system prompt, Chat duplicate stop threshold)
  8. Review (Review pipeline editor, Max pipeline rounds; loop prompt moved out)
- All 22 field ids unchanged; `settings.js` untouched (no flat-form DOM
  traversal existed).
- CSS (`forms.css`) already styles `.settings-section` (heading with
  bottom border, two-column label/input grid, consistent spacing) — no
  changes needed.
- Updated `ralphman/tests/settings.test.js` SECTION_HEADINGS to the new
  names/order; existing tests already assert section order, all 22 fields
  inside sections, GET population, save payload, and reset.
- Verified: `node run-all.js` → 12/12 JS files pass (settings: 59/59);
  `python run_tests.py` → all 64 Python modules PASS + all JS suites pass.