# Progress

## Iteration: split loop-program tests into a tests/ folder

- Split `test_ralph.py` (786 lines) into cohesive modules under `tests/`:
  - `tests/network_guard.py` — shared fail-fast network blocking + its own test
  - `tests/test_normalize.py` — tool-result normalisation
  - `tests/test_duplicate_flow.py` — duplicate ladder with stubbed tool layer
  - `tests/test_duplicate_tools.py` — duplicate ladder against real tools
    (read_file, write_file, edit_file, run_command)
  - `tests/test_progress_phase.py` — end-of-iteration progress phase + promise handling
  - `tests/test_progress.py` — PROGRESS.md stuck notes
  - `tests/test_main.py` — `ralph.main` exit codes
- Each module imports the network guard via `setUpModule`/`tearDownModule`
  and inserts the repo root on `sys.path` so it also runs standalone.
- Updated README file table (`test_ralph.py` -> `tests/`).

## Verification

- `python -m unittest discover -s tests -t .` -> 22 tests, OK (same count as before).
- Each `tests/test_*.py` also passes when run directly.
- `python -m unittest tools.test_tools tools.test_intent` -> 55 tests, OK.
