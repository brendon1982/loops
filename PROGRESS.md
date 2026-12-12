# Progress

## Goal: End-of-iteration progress phase in the agent runner — DONE

### What landed

- `ralphman/agent/steps.py` `_run_iteration`: phase logic mirroring the
  loop engine — `work_steps = max(1, max_steps - progress_steps)` when
  the run has a progress store and `progress_steps > 0`; at
  `step > work_steps` the phase message (`shared/prompts.py`
  `progress_message`, reused as-is — its wording fits the review runner)
  is appended and a `progress_phase` event is emitted. A text reply
  during the phase emits `complete_ignored` and does NOT complete the
  run; the run completes on a text reply outside the phase. Like the
  loop, nothing ends the phase early. Documented in the docstring: the
  record is model-written only (no engine diagnostic notes / stuck
  ladder for pipeline runs).
- `ralphman/agent/runner.py`: `progress_steps`/`progress_store` wired
  into `_AgentState`; phase disabled when either is absent.
- `ralphman/loop/tests/fakes.py` `FakeChat`: added `user_snapshots`
  (per-call snapshot of user-message contents) — `calls` records the
  live message list, so later appends mutated earlier entries and made
  conversation-position assertions unreliable.
- `ralphman/agent/tests/test_runner_progress_phase.py`: 4 tests —
  phase boundary (message + event at step 4, work phase ends at
  `work_steps`), completion-ignored-during-phase, phase-disabled
  (None/0), and the end-to-end handover proof (iteration 1's phase
  `progress_update` lands in the store; iteration 2's system prompt
  carries the sentinel).
- `ralphman/agent/tests/test_runner_caps.py`: the old
  "accepted and ignored for now" test replaced with
  "without store keeps current behaviour".

### Verification

- `python -m unittest ralphman.agent.tests.test_runner_progress_phase`
  — 4/4 OK.
- `python -m unittest ralphman.agent.tests.test_runner_caps
  ralphman.loop.tests.test_engine_steps` — 15/15 OK.
- Full suite: 1005 tests, 2 failures — both in
  `test_run_tests_parallel.py`, confirmed pre-existing at HEAD via
  `git stash` (unrelated to this goal).

### Cleanup

- Removed stray empty `nul` file (Windows artifact).