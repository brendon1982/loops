# Goal 36 — Verify test_coordinator_scheduling is deterministic under load

## Objective

Verify the fix for the test_coordinator_scheduling race (Goal 35)
holds under load.

## Verification steps

1. Run the module 20 times in a row:
   `python -m unittest ralphman.tests.test_coordinator_scheduling`
   — must be 20/20 OK.
2. Run the full suite (`python run_tests.py`) at least 3 times — must
   pass every time, with no failures in `test_coordinator_scheduling`.
3. If practical, run the module under artificial CPU contention
   alongside the full suite to confirm the race window is closed under
   stress.

If any run fails, the fix is incomplete — return to the fix goal with
the new traceback. Do not complete this goal on a single green run;
the whole point is that the failure is intermittent.

## Constraints

- Follow AGENTS.md test discipline.

## Depends on

Goal 35 — Fix the test_coordinator_scheduling race.
