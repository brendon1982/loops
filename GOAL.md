# Goal — Add a `feature_rerun_pipeline` chat tool

## Context

A feature can end up stranded in `reviewing` with no pipeline ever
running:

1. **Crash mid-pipeline.** Startup recovery (`Coordinator.recover` in
   `ralphman/coordinator/feature_state.py`) fails the stale run and
   flags the feature, with the settled policy that a partial pipeline
   is never auto-re-run — the user decides. But no user action exists:
   the UI's Resolve button only moves the feature back to `running`,
   and the board API's `move_feature` never publishes a
   `feature.reviewable` event. Only the rollup hook (`on_card_done`,
   when the last goal card lands in `done`) publishes it.
2. **Silent publish failure.** `publish_reviewable` in
   `ralphman/coordinator/publishing.py` is best-effort with a bare
   `except: pass`, so a hiccuped durable publish strands the feature
   identically.

The dead-end is total: the feature can never reach `complete` (the
completion guard refuses while the latest run is `failed`), and the
`reviewing` status blocks the entire scheduler queue. Today the only
escape is hand-publishing a row into the durable queue.

The fix is a new chat tool — the house style is deliberately
tool-first: the board UI gets no re-run button, and no HTTP endpoint
is added. Tools are pure Python functions taking a `BoardStore` and
returning a model-visible string (see `tools/feature_tools.py`).

## What to do

### 1. New tool module `tools/feature_rerun_tools.py`

Follow the shape of `tools/feature_tools.py` and
`tools/feature_pipeline_tools.py` exactly:

- `TOOL_NAME_RERUN = "feature_rerun_pipeline"` and a `TOOL_SPEC`
  (JSON-schema parameters: `feature_id` string, required;
  `additionalProperties: False`).
- One function `feature_rerun_pipeline(store, feature_id) -> str`.
  Errors are always `error: ...` strings; no exception escapes.
- Export a `FEATURE_RERUN_TOOL_SPECS` list, mirroring
  `FEATURE_TOOL_SPECS`.

### 2. Tool semantics

- Validate the feature exists (`store.get_feature`; a missing feature
  is an `error:` result).
- Refuse when a pipeline run is already in flight: the feature's
  latest run (`store.list_pipeline_runs(feature_id)[-1]`) has status
  `running`. Return an `error:` string naming the in-flight run id.
- Accept the feature when its status is `reviewing`, or when it is
  `attention` / carries `needs_attention` from a recovery flag (the
  re-run supersedes the stale failure). Refuse any other status with
  an `error:` string explaining that only a stranded `reviewing`
  (or recovery-flagged) feature can be re-run.
- On success:
  1. Publish the handoff event through the **same contract** the
     rollup hook uses — `events_log.publish(FEATURE_REVIEWABLE_TOPIC,
     FEATURE_REVIEWABLE_TOPIC, contract.make_feature_reviewable(
     feature_id, card_id))` where `card_id` is any one of the
     feature's card ids (the payload only identifies the feature;
     `make_feature_reviewable` types `card_id` as `Optional[str]`,
     so pass the first card's id, or `None` when the feature has no
     cards). One code path with the hook so the two cannot drift.
  2. Clear the recovery flag: `store.update_feature(feature_id,
     needs_attention=0)` and strip the trailing
     `[attention] ...` note from the feature's description (the note
     is appended by the coordinator's `_note_attention`; remove the
     note text, keep everything before it, trim trailing whitespace).
  3. Return a model-visible string confirming the re-run was queued,
     naming the feature id and that the pipeline consumer will pick
     the event up on its next poll.

### 3. Wiring

- `tools/chat_registry.py`: append `FEATURE_RERUN_TOOL_SPECS` to the
  `TOOLS` list alongside `FEATURE_TOOL_SPECS`.
- `tools/core/registry_names.py`: add `"feature_rerun_pipeline"` to
  the same registries the other feature tools appear in (check both
  occurrences of `feature_update` and mirror them).
- `tools/core/board_dispatch.py`: add the dispatch entry, mirroring
  the `feature_update` lambda.
- The tool is chat-only, like the other feature tools — never
  register it for the loops.

### 4. Tests

Follow the existing tool-test patterns (`tools/test_tools.py`,
`tools/test_feature_watch.py`):

- Happy path: a stranded `reviewing` feature (latest run `failed`)
  gets a `feature.reviewable` row in the durable log (assert via the
  events log the tool publishes to — use the test seam
  `events_log.set_default_log` with a throwaway database, as
  `test_events_contract.py` does), `needs_attention` clears, the
  `[attention]` note is stripped, and the result string confirms.
- Refusal: latest run `running` → `error:` naming the run.
- Refusal: feature status `draft` or `complete` → `error:`.
- Acceptance: feature in `attention` with the recovery flag →
  succeeds.
- Missing feature id / unknown feature id → `error:` strings.
- Registry tests: the new tool appears in the chat registry's
  `TOOLS` and in the dispatch table (mirror whatever the existing
  feature tools assert).

## Constraints

- No HTTP endpoint, no board UI changes, no automatic re-triggering
  anywhere (the housekeeping sweep must NOT re-publish — the user
  decides, always).
- No behavior changes to existing tools or the coordinator.
- New Python files must stay under 500 lines (AGENTS.md).
- Run the narrowest tests first, then the full suite
  (`run_tests.py` / `run_tests_parallel.py`) before completing.
- Commit only when the goal is fully achieved and verified.
