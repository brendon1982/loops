# End-of-iteration progress phase in the agent runner

Implement the dedicated end-of-iteration progress phase in the agent
runner, mirroring the loop engine's logic (`ralphman/loop/steps.py`
`run_iteration`).

## 1. Phase logic (in `ralphman/agent/steps.py` after the split)

When the run has a progress store and `progress_steps > 0`, reserve the
last `progress_steps` steps of each iteration:
`work_steps = max(1, max_steps - progress_steps)`; when `step > work_steps`
and the phase has not started, append the progress-phase user message and
emit a `progress_phase` event. Reuse `shared/prompts.py`
`progress_message(steps)` if its wording fits (it references
`progress_update` by name — verify; add a review-specific variant in
`shared/prompts.py` if the loop's text needs adjusting, keeping the loop's
output byte-identical).

## 2. Completion semantics

Mirror the loop's guard — a plain-text reply during the progress phase
does NOT complete the run (the loop ignores complete/blocked promises
there); the run completes on a text reply outside the phase. Decide and
document what ends the phase early (the loop simply lets the phase run its
steps; match that unless there is a reason not to).

## 3. Store wiring

The phase's `progress_update` calls execute against the run's
`ProgressStore` (wired by the previous goal); the engine writes no
diagnostic notes for pipeline runs (no stuck ladder here) — document that
the record is model-written only.

## 4. Settings flow

`progress_steps` comes from the step config via the coordinator plumbing
landed earlier; `None`/0 disables the phase (today's behavior preserved
for any caller that does not pass it).

## Tests

Phase-boundary test (work phase ends at `work_steps`, phase message
appended, `progress_phase` event emitted), completion-ignored-during-phase
test, phase-disabled test (`progress_steps` None/0 keeps current
behavior), and an end-to-end fake-chat test where iteration 2's system
prompt contains what iteration 1's phase appended — the actual handover
proof. Run the full suite before completing.

## Dependencies

Depends on the runner split (the phase logic lands in the extracted
`steps.py`) and on the progress-record store goal (the phase writes to
the store).