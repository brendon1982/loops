# PROGRESS

## Goal: parallel test runner (shard Python suites across processes)

### Done

- **`run_tests_parallel.py`** (new, additive — `run_tests.py` untouched):
  - Discovers all 50 Python test modules across `tests/`, `tools/`,
    `shared/tests/`, `ralphman/tests/`, `ralphman/loop/tests/`, and
    `test_ralph_feeder.py` (`--list` to see them).
  - Sorts modules deterministically, shards round-robin across
    `N = os.cpu_count()` workers (`-j N` to override), runs each module
    in a fresh subprocess via `multiprocessing` **spawn** context.
  - Captures per-module stdout/stderr (no interleaving); prints failing
    module output, then a summary table (module, status, seconds) plus
    wall time vs sequential sum. Exits non-zero on any failure.
  - `-k <substr>` filter (repeatable); `--js` optionally runs the JS
    suite via node afterwards (skipped if node absent).
- **`test_run_tests_parallel.py`** (new, 15 tests, all pass): discovery
  completeness/uniqueness/sortedness, sharding (exactly-once,
  deterministic, balanced, edge cases), summary formatting, `_run_one`
  pass/fail/unstartable-command, and end-to-end `main()` exit-code
  propagation with a real failing dummy module.

### Key finding

`test_migrations` and `test_board_migrations` do
`from ralphman import migrations`, which needs the repo root on
`sys.path`. `run_tests.py`'s ralphman suite command
(`cwd=ralphman/`, `-s tests -t tests`) happens to work in full-suite
discovery on this machine (verified: full discovery exits 0), but the
parallel runner uses the more robust `cwd=ROOT`,
`-s ralphman/tests -t ralphman/tests -p <file>` per module, which works
for every module in isolation. The sequential `run_tests.py` path was
left exactly as-is per the goal's constraint.

### Verified

- `python run_tests_parallel.py -j 8`: 50/50 PASS, wall 30.5s vs
  sequential sum 171s (~5.6x).
- `python run_tests_parallel.py -j 16`: 50/50 PASS, wall 26.5s.
- `python run_tests.py --python-only`: still works, all suites PASS
  (88.5s), unchanged.
- `python -m unittest test_run_tests_parallel`: 15/15 OK.

### Current state

All acceptance criteria are met and verified (see Verified above).
Changes are uncommitted in the working tree: new files
`run_tests_parallel.py`, `test_run_tests_parallel.py`, updated
`PROGRESS.md` (plus pre-existing uncommitted edits from earlier goals:
`GOAL.md`, `ralphman/tests/test_board.py`, `goals/`,
`investigations/`).

### Final state

- Re-verified this iteration: `test_run_tests_parallel` 15/15 OK;
  `run_tests_parallel.py -j 8` 50/50 PASS, wall 31.5s vs sequential
  sum 176.5s (~5.6x).
- Committed as `afd8d46` ("Add parallel test runner: shard Python test
  modules across processes"). No push.
- Goal fully achieved.