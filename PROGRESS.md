# Progress — Goal 07: Logs view polish + documentation

## Done

### Phase 7 — Logs view polish (`static/js/runs.js`, `static/css/runs.css`)

- Ported the chat's visual language into the filesystem-based Logs view:
  - **Collapsible tool bubbles**: tool calls render as one-line summaries
    (`🔧 name — hint`, chat-style hint logic: command for run_command,
    path for file tools, compact JSON otherwise) with the full payload
    hidden until expanded. Tool results render as `✓ $ command → exit N`
    bubbles with the full output on expand. The summary is a real
    `<button>` (keyboard-accessible, `aria-expanded`); clicking the head
    or the summary toggles (the summary stops propagation so it toggles
    exactly once).
  - **Distinct styling per event kind**: model messages get the assistant
    accent (`event-model`), tool bubbles the muted tool background
    (`event-collapsible event-tool`), duplicate warnings a warn border
    (`event-warning`), blocked/stuck/error a danger border (`event-error`),
    complete an ok border (`event-ok`), and progress notes / iteration
    markers a dashed muted style (`event-note`).
  - Friendly text for the ralph2 event kinds the exporter mirrors
    (progress_phase, reflection, no_action, empty_response, truncated
    tool calls, complete/blocked ignored, step_limit, max_iterations,
    stopped, iteration_start/end).
- Kept the filter box and match-count behaviour unchanged; extended the
  search text to include tool-call names/arguments so filtering by tool
  name works.
- Run list untouched: filesystem dates (from run-folder ids) still shown
  exactly as before. The Logs view remains filesystem-based.
- No shared-helper module existed (goal 05 kept the helpers inside
  chat.js/board.js), so the runs module carries its own small copies,
  matching the established pattern.

### Phase 8 — Documentation

- `ralphman/README.md`: six views (Chat, Board + scheduler controls,
  Settings added/updated), new API endpoint table (chats, board,
  scheduler), the four migration schemas (`chats`, `chat-messages`,
  `board`, `goal`) with database locations, the "SQLite is the source of
  truth; `.ralph/` is a derived archive" rule, and the frozen
  disaster-recovery note (`ralph/` + `ralph_feeder.py` + `goals/`).
- Root `README.md`: updated the RalphMan section (six views, source-of-
  truth rule, disaster-recovery note), module/stylesheet lists, and the
  Files table (`ralph2/`, updated `ralph/`, `ralph_feeder.py`, `.ralph/`
  rows).

### Tests

- `ralphman/tests/runs.test.js`: updated the two collapse tests for the
  new bubble model (plain model bubbles are never collapsed; collapsible
  tool bubbles are), added tests for summary-button expansion
  (single-toggle + aria-expanded), per-kind styling (model/tool/warning/
  error/ok/note), and completion/blocked/error/stopped severities.

## Verification

- `node ralphman/tests/run-all.js` — 11/11 files pass (runs: 23 tests).
- `python -m unittest discover -s ralphman/tests` — 313 tests OK.
- `ralph/`, `ralph_feeder.py`, `goals/` untouched (the feeder deleted
  `goals/07-logs-polish-docs.md` after consuming it; restored via
  `git checkout -- goals/07-logs-polish-docs.md`).

## Next step

All definition-of-done items are satisfied. Next iteration: commit the
workspace changes (runs.js/runs.css polish, runs.test.js, both READMEs,
PROGRESS.md) with a concise message, then output COMPLETE.