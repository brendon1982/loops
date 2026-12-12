# Goal 17 — Progress record: round-aware consolidation + condensation

## Problem

Goals 14-15 give the pipeline's progress record one row per round,
but consolidation still reads the concatenated view of all rounds
(`round=None`) and nothing bounds the *stored* size: a feature that
runs many rounds accumulates every round's full text, and
condensing older rounds relies entirely on agent discipline (the
truncation marker suggests it, but nothing enforces it).

This goal makes consolidation round-aware and adds coordinator-
enforced condensation so the stored record stays bounded.

## Scope

1. **Consolidation view** (`ralphman/coordinator/pipeline.py`
   `_run_consolidation` / `_consolidation_goal_text`): consolidation
   reads the record round-aware — e.g. the latest round verbatim
   plus a condensed digest of older rounds, or all rounds with the
   truncation marker guiding condensation. Decide the exact view in
   the goal's first iteration and record it in the goal's progress
   notes; the key property is that consolidation sees enough history
   to propose sensible follow-up goals without the prompt growing
   without bound.
2. **Coordinator-enforced condensation**: after a round's review
   steps finish (or before consolidation runs), the coordinator
   condenses the record when it exceeds a threshold — e.g. keep the
   latest round verbatim and replace older rounds with a short
   `## History` summary. Two implementation options, pick one:
   - **Mechanical**: the coordinator truncates/summarizes older
     round rows itself (no agent call) — deterministic, cheap, but
     the summary is mechanical.
   - **Agent-assisted**: a small agent pass (or the consolidation
     agent itself, via `progress_update` mode 'replace') condenses
     older rounds — richer summaries, but costs an agent run.
   Prefer the mechanical option for the first landing; the agent-
   assisted variant is future work.
3. **Threshold**: a setting or a constant (e.g. condense when the
   concatenated record exceeds `PROMPT_LIMIT` / 2 characters). Keep
   it simple; the point is a hard bound on stored growth, not a
   tuned policy.
4. **Round deletion is allowed**: condensation may delete old round
   rows (the record is a ledger, not an audit log — the pipeline
   runs table already records per-round outcomes). Document this in
   the store API if `delete_round` / `replace` semantics change.

## Compatibility contract

- A feature with one round behaves exactly as today.
- The pipeline runs table (`pipeline_runs` / `pipeline_steps`) is
  untouched — it is the audit log; the progress record is the
  working ledger.
- The loop's goal DBs are untouched.

## Tests

- Extend `ralphman/tests/test_coordinator_progress_record.py`:
  after N rounds exceeding the threshold, older rounds are
  condensed/deleted and the latest round survives verbatim;
  consolidation's view includes the condensed history.
- Test the threshold boundary: a record under the threshold is not
  condensed.
- Run the full suite before completing.

## Out of scope

- Agent-assisted condensation (future work).
- A `step` dimension (per-agent records).
- Changes to the pipeline runs/steps audit tables.

## Dependencies

- Goal 15 (round-scoped store API).
- Goal 16 (coordinator round wiring).

## Loop budget

Target: ~10 iterations / ~50 steps. The condensation logic is small;
most of the budget is deciding the consolidation view, tests, and
the full suite run.