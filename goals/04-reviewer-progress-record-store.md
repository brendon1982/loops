# Per-feature reviewer progress record store and progress_update tool wiring

Give review and consolidation agents a durable progress record.

## 1. Store

A per-feature `ProgressStore` in its own DB file, e.g.
`data/review-progress/<feature_id>.db` (`ProgressStore` from
`ralphman/loop/progress_store.py` is already path-generic — reuse it, do
not fork it). The coordinator owns the lifecycle: create/open it per
pipeline round in `_run_pipeline_locked` (or `_execute_round`) and pass it
down. Decide and document the round semantics: append a `## Round N`
section per round and let `read_for_prompt`'s head+tail truncation manage
growth (the store's section-snap logic already respects `##` headings).

Open question (decide before starting): append `## Round N` per round vs.
reset the record each round. Leaning: append + truncation, since the
store's section-snap logic already handles it; reset-per-round is
defensible if stale findings should not leak between rounds.

## 2. Tool wiring

The review registry gains the `progress_update` spec
(`tools/progress_update.py` — reuse the pure tool function; do not fork
it). The dispatch path in `tools/core/` already routes `progress_update`
when a `progress_store` is provided; wire the review/consolidation
registries' `execute_tool` to accept the store the same way the loop
registry does. The record DB is NOT board.db — the registry stays
board-free.

## 3. Prompt injection

`ralphman/agent/runner.py`'s `_build_system_prompt` gains an optional
`progress_text` parameter; when the run has a progress store, the runner
reads `read_for_prompt()` each iteration and injects a
`## Progress record` section (mirror `ralphman/loop/context.py`'s
`build_system_prompt`). Update the runner docstring: it currently claims
"no progress record" — that is now false for pipeline runs.

## 4. Consolidation

Consolidation inherits the record automatically (same registry lineage) —
consolidation reads the reviewers' findings from the record instead of
guessing at workspace files. Update `_CONSOLIDATION_PROMPT` and
`_consolidation_goal_text` in `ralphman/coordinator/pipeline.py` to point
at the progress record.

## Tests

Store lifecycle test (record persists across two rounds of a fake
pipeline run), tool dispatch test through the review registry, and a
prompt-injection test asserting the record text appears in the system
prompt of iteration 2. Run the full suite before completing.

## Dependencies

Depends on the per-step progress-phase settings goal (the `progress_steps`
plumbing lands there).