# Python test profiling toolkit

Ad-hoc, read-only profiling tools for the repository's Python test
suites (`tests/`, `tools/`, `ralphman/tests/`, `ralphman/loop/tests/`).
None of them modify the repo or the suites; all are invoked from the
repository root. Generated output lands in this folder
(`profile/`, `per_test_times.csv`) and is disposable — safe to delete.

## Wall-clock measurement

The suite is dominated by thread blocking that `cProfile` attributes to
C-level frames, so per-test wall-clock time is the honest signal for
"where is the time going".

* `per_test_driver.py` — runs every `ralphman/tests/` module (one
  module per subprocess, so memory cannot accumulate), times each
  individual test, writes `per_test_times.csv` here, and prints the
  slowest tests plus aggregates by module / class.

  ```bash
  python investigations/python-profiling/per_test_driver.py [--top N] [--jobs N]
  ```

* `per_test_single.py` — one module's wall-clock timing in a fresh
  process; invoked by the driver, but runnable directly:

  ```bash
  python investigations/python-profiling/per_test_single.py <module_name>
  ```

* `per_test_profile.py` — standalone single-process variant of the
  per-test profiler (`--top N`, `--out FILE`):

  ```bash
  python investigations/python-profiling/per_test_profile.py
  ```

## cProfile harness

* `profile_tests.py` — runs the standard suites (`tests`, `tools`,
  `ralphman`, `loop`) in-process under `cProfile` and writes one
  `.pstats` file per suite plus a combined `profile/profile_all.pstats`
  into this folder.

  ```bash
  python investigations/python-profiling/profile_tests.py [suite ...]
  ```

* `profile_board.py`, `profile_six_modules.py` — narrower variants
  that profile specific test modules and print top costs.

## Analyzing pstats output

* `profile_top.py [pstats] [tottime|cumtime] [N]` — slowest frames
  overall (defaults to `profile/profile_all.pstats`, tottime, top 30).
* `profile_top_project.py` — slowest *project* frames only.
* `profile_aggregate.py [pstats]` — totals aggregated by project
  module/package (stdlib separated out).
* `profile_by_testmodule.py <pstats>` — per-test-module time
  breakdown.

## Per-module wall timers

* `time_ralphman_modules.py` — every module in `ralphman/tests/`,
  sequentially, per-module wall time.
* `time_six_modules.py` / `time_tools_modules.py` — the same for the
  six historically slow modules / the `tools/` suite.

## Notes

* The board-focused markdown findings from these runs live beside this
  folder at `investigations/slow-python-tests.md`.
* `profile_aggregate.py` and `profile_top*.py` take the pstats path as
  an argument; the default path resolves relative to this folder.
