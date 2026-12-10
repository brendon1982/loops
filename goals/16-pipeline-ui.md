# Goal 16: Pipeline UI

Render the review pipeline in the UI: pipeline runs, per-step
feedback, and goal proposals inside the feature dialog, with live
updates. This completes the feature-level work loop visually.

Depends on: goals 13, 14 (pipeline storage + coordinator), 15
(feature dialog exists).

## Context — the existing patterns to copy

- `ralphman/static/js/board.js` / feature dialog (goal 15): where
  pipeline data renders.
- Event rendering: the chat-style event bubbles
  (`tool-bubble.js`, events dedupe by seq, SSE append) — reuse for
  pipeline step transcripts.
- SSE: `ralphman/events.py` board channels — add pipeline channels
  (e.g. `feature-<id>` pipeline events) following the existing
  pattern; `ralphman/static/js/events.js` for client plumbing.
- API: new read endpoints for pipeline data (see below).

## What to build

1. **API endpoints** (read-only):
   - `GET /api/board/features/<id>/pipeline` — runs (round, status,
     timestamps, outcome) with their steps (name, status, tokens,
     steps, error) and proposals (title, body, rationale, status,
     materialized card id).
   - `GET /api/board/features/<id>/pipeline/runs/<run>/steps/<step>/events`
     — the step's event transcript (paged, same shape as goal
     events).

2. **Feature dialog — pipeline section**:
   - List of rounds (newest first): round number, status, outcome
     summary ("2 findings → 2 goals" / "clean").
   - Per step: name, status, duration/tokens; expandable transcript
     (chat-style bubbles, collapsible tool calls) reusing the event
     rendering.
   - Proposals: title, rationale, status (proposed/materialized/
     rejected); materialized ones link to the goal dialog.
   - Attention state: when the feature needs attention, show why
     (failed goal / round cap) with a resolve affordance.

3. **Live updates**: SSE pushes pipeline run/step status changes and
   new events; the dialog appends without a full re-render (dedupe
   by seq, same discipline as goal events).

4. **Tests**:
   - Python: endpoint tests (shape, paging, 404s), SSE event tests.
   - JS: extend the board/dialog tests — pipeline section renders,
     transcripts expand, live append, proposal links.

## Acceptance criteria

- [ ] Pipeline runs, step feedback, and proposals are visible in
      the feature dialog with transcripts.
- [ ] Updates arrive live via SSE.
- [ ] Python and JS tests pass; the full test suite passes.
