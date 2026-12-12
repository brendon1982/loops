# Progress — Goal 13: reword duplicate-loop reflection nudge

## Done

- `shared/prompts.py::chat_reflection_message`: opening changed from
  "You are repeating yourself." to "You seem to be stuck in a loop.";
  rest of the message (blocked-command block, numbered guidance,
  target hint) unchanged.
- `shared/prompts.py::reflection_message`: kept the existing
  "You are stuck." opening per the goal (already the better framing).
- `ralph/prompts.py` (frozen v1 loop): applied the same wording change
  to its `chat_reflection_message` copy and noted the sync/divergence
  in the module docstring (shared copy also takes an optional `target`
  hint; the frozen copy does not).
- Tests updated: `ralphman/tests/test_chat_engine_duplicates.py` now
  asserts "You seem to be stuck in a loop" (2 assertions).
  `tests/test_duplicate_flow.py` needed no change ("You are stuck."
  wording unchanged). Grep confirmed no other assertions on the old
  phrases (only GOAL.md and historical .ralph run logs mention them).
- Fixed a pre-existing guardrail violation surfaced by the full suite:
  `ralphman/settings/defaults.py` comment referenced "(goal 11)";
  dropped the number per AGENTS.md "No goal/file numbers in comments".

## Verification

- `python -m unittest ralphman.tests.test_chat_engine_duplicates` — OK (7 tests)
- `python -m unittest tests.test_duplicate_flow` — OK (1 test)
- `python run_tests_parallel.py` — PASS (161 modules, 2029 tests, 0 failures)