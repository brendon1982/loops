# Goal 07: Logs view polish + documentation

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01–06 are done. This goal is the final polish: Phase 7 (Logs view
visual polish) and Phase 8 (docs).

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- The Logs view stays filesystem-based (`.ralph/` folder) and keeps
  showing filesystem dates — that is a feature, not a bug.
- Dependency-free frontend; JS tests via the existing harness.

## What to build

### 1. Logs view polish (`static/js/runs.js`, `static/css/runs.css`)

Port the chat's visual language into the existing Logs view:
- Collapsible tool-call bubbles (same interaction pattern as the chat /
  board card detail — reuse the shared rendering helpers if goal 05
  extracted them).
- Distinct styling per event kind (model message, tool call, tool result,
  duplicate warning, progress note, completion/blocked/error).
- Keep the existing filter box and match-count behaviour.
- Keep filesystem dates in the run list exactly as they are today.

### 2. Documentation

- Update `ralphman/README.md`:
  - New Board view and scheduler controls.
  - New API endpoints (board, scheduler).
  - New schemas (`board`, `goal`) and where their databases live.
  - The "SQLite is the source of truth; `.ralph/` is a derived archive"
    rule.
  - A note that `ralph/` + `ralph_feeder.py` + the `goals/` folder are the
    frozen disaster-recovery path, kept for manual loop execution.
- Update the root `README.md` if it describes the architecture.

### 3. Tests

- JS behavior tests for the polished Logs view via the harness.

## Definition of done

- [ ] `node ralphman/tests/run-all.js` passes (new + existing tests).
- [ ] Logs view renders exported runs with chat-style polish and file
      dates intact.
- [ ] READMEs updated.
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.
