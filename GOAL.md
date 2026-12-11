# Goal 25: New chat tool for feature pipeline visibility

The chat tool set cannot see a feature's review pipeline at all. The
HTTP API can (`GET /api/board/features/<id>/pipeline`, plus the
pipeline summary embedded in `list_features`/`get_feature`), but the
chat tools have no equivalent — `feature_read` shows only the record,
cards, and history. This is why a failed pipeline round was invisible
through the tools without dropping to raw `board_query`.

## Decision (settled)

Build this as a **separate tool**, not as a section inside
`feature_read`: a feature that goes through many review rounds can
produce a voluminous pipeline transcript, and folding it into
`feature_read` would pollute that tool's output.

## Scope

1. New tool `feature_pipeline(store, feature_id, ...)` in
   `tools/feature_tools.py` (or a sibling module), mirroring the data
   the API's `_feature_pipeline_payload` exposes:
   - every pipeline run (round, status, outcome, started/finished)
   - each run's steps (name, status, tokens, steps, error)
   - the run's proposals (title, status, materialized card id)
   - optional paging/limit knobs so a long history stays bounded
     (follow the `history_limit` convention from `goal_read` /
     `feature_read`).
2. Optionally a companion `pipeline_events` tool (paged event
   transcript for one run/step, mirroring `goal_events` and the API's
   `pipeline_step_events`) — include it if it stays small; otherwise
   file it as follow-up.
3. Register the tool in `tools/core.py` (`FEATURE_TOOLS` and the
   chat-only routing sets), add dispatch + labelling in
   `make_execute_tool` / `make_tool_metadata`, and add the intent
   signature (`feature:<feature_id>`) where the other feature tools
   are handled.
4. Tests in `tools/test_feature_tools.py` (or a new test module):
   happy path against a seeded board, unknown feature id, limit
   handling, and registry routing (the tool must be chat-only, like
   the other feature tools).

## Out of scope

- Search indexing of pipeline data (Goal 26).
- Any write operations on pipeline rows (read-only visibility).
