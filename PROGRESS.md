# Progress — Goal 25: `feature_pipeline` chat tool

## Iteration 1 (investigation only — no code written yet)

Explored the workspace; no implementation changes made. Findings:

### Data sources (all read-only, in board.db)
- `ralphman/board.py` (BoardStore) already exposes everything needed:
  - `get_feature(feature_id)` — raises `FeatureNotFoundError` for unknown ids.
  - `list_pipeline_runs(feature_id)` — oldest first; fields: id, feature_id,
    round, status, started, finished, outcome.
  - `list_pipeline_steps(run_id)` — execution order; fields include name,
    status, started, finished, tokens, steps, error (skip system_prompt).
  - `list_proposals(feature_id)` — oldest first; fields: id, run_id, title,
    body, rationale, status, created, materialized_card_id.
  - `store.board_path` + `store.journal_mode` available for direct SQL.
- `pipeline_events` table (migration 11): seq, run_id, step_id, iteration,
  kind, step, payload, created. The API's `pipeline_step_events`
  (`ralphman/board_api.py:303`) pages by `seq > after_seq ORDER BY seq`.
- API reference shapes: `_feature_pipeline_payload` (board_api.py:376) and
  `feature_pipeline` (board_api.py:~460, runs newest-first with steps +
  per-run proposals).

### Conventions to follow
- Tool module pattern: `tools/feature_tools.py` (specs, `_positive_int`
  limit validation, `_fmt_time`, `error: ...` strings, no escaping
  exceptions). `tools/board_insight.py` has `_connect_readonly`
  (`sqlite_conn.connect(path, mode="readonly")`), `_fmt_payload`
  (truncates at MAX_PAYLOAD_CHARS=400), and `goal_events` as the paging
  model for the events tool.
- `tools/sqlite_conn.connect` modes: "readonly" opens `file:...?mode=ro`;
  "reader" is a plain connection (no pragma). Use "readonly" for the new
  tools' direct SQL.
- Registration in `tools/core.py`: add to `FEATURE_TOOLS` (chat-only),
  `FEATURE_CARD_TOOLS` (per-feature intent), `_FEATURE_DISPATCH`, and
  import the function. `_feature_label` already handles any tool with a
  `feature_id` argument — no change needed there. `FEATURE_TOOL_SPECS`
  is appended to the chat registry's TOOLS in `tools/chat_registry.py`.
- Intent signatures (`tools/intent.py`): `intent_signature` currently has
  NO feature branch — `feature_*` tools fall through to `other:<name>`
  (exact-args hash via `operation_key`). The goal says to add the
  `feature:<feature_id>` signature "where the other feature tools are
  handled"; note `FEATURE_CARD_TOOLS` in core.py is currently unused
  outside its definition. Decide: add a `feature_intent` branch in
  intent.py (per-feature tools -> `feature:<id>`, listing tools ->
  `feature:list:<status-or-filter>`) and wire it in `intent_signature`
  / `operation_key` for `feature_`-prefixed names.

## Iteration 2 — IMPLEMENTED AND VERIFIED

### New module: `tools/feature_pipeline_tools.py`
- `feature_pipeline(store, feature_id, runs_limit=None)` — mirrors the
  API's `feature_pipeline` payload: runs newest first (round, status,
  outcome, started/finished), each run's steps (id, name, status,
  tokens, steps, error, timestamps), and per-run proposals (id, title,
  status, materialized card id). `runs_limit` (default 10, max 50)
  bounds long histories with a "... N more run(s) not shown" marker.
  Unknown/missing feature id -> `error: ...` (FeatureNotFoundError).
- `pipeline_events(store, run_id, step_id, after=None, limit=None)` —
  one step's transcript from board.db's `pipeline_events` via
  `sqlite_conn.connect(store.board_path, mode="readonly")`; paged by
  `after` (seq high-water mark), default limit 100 / max 500, payload
  rendered through `board_insight._fmt_payload`. Missing run/step ->
  `error: pipeline run/step not found`.
- Specs `FEATURE_PIPELINE_TOOL_SPECS` appended to the chat registry's
  TOOLS (after FEATURE_TOOL_SPECS).

### Registration (`tools/core.py`)
- Both names added to `FEATURE_TOOLS` (chat-only routing) and
  `feature_pipeline` to `FEATURE_CARD_TOOLS`.
- `_FEATURE_DISPATCH` entries for `feature_pipeline` and
  `pipeline_events`; imports added. `_feature_label` needed no change
  (feature_id branch); `pipeline_events` labels as bare name.

### Intent (`tools/intent.py`)
- New `FEATURE_CARD_TOOLS` set + `feature_intent()`: per-feature tools
  (`feature_read/update/delete/pipeline`) -> `feature:<feature_id>`;
  listing tools (`feature_list/create`) -> `feature:list:<status-or-title>`
  or `feature:list:all`. `pipeline_events` -> `pipeline_events:<run>:<step>`.
- Wired into `intent_signature` and `operation_key` for `feature_*`
  names and `pipeline_events`.

### Tests
- `tools/test_feature_tools.py`: new `FeaturePipelineTests` (happy path
  with seeded runs/steps/proposals, empty marker, unknown feature,
  missing id, runs_limit truncation, bad limit) and `PipelineEventsTests`
  (seq-order happy path, after paging, limit marker, unknown run/step,
  missing ids). `RegistryDispatchTests` extended: both new tools
  dispatch through the chat registry, degrade on a broken store, and
  are unknown in the loop registry.
- `tools/test_tools.py`: both exact TOOLS-order assertions updated.
- `tools/test_intent.py`: new `FeatureIntentTests` (per-feature
  collapse, argument-independence, missing id, listing filters,
  operation_key, pipeline_events scoping).

### Verification (all run)
- `python -m unittest tools.test_feature_tools tools.test_tools
  tools.test_intent` — 137 tests OK.
- `python -m unittest discover -s tools` — 423 tests OK.
- `python -m unittest discover -s ralphman/tests -p "test_pipeline*.py"`
  — 17 tests OK; `tests.test_duplicate_flow tests.test_duplicate_tools`
  — 9 tests OK (operation_key consumers unaffected).

## Goal 25 complete — ready to commit.
