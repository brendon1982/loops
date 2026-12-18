#!/usr/bin/env python3
"""Run the repository's Python test suites in parallel across processes.

Usage:
    python run_tests_parallel.py            # N = os.cpu_count() workers
    python run_tests_parallel.py -j 4       # 4 workers
    python run_tests_parallel.py --list     # show the module list and exit
    python run_tests_parallel.py -k board   # only modules matching a filter
    python run_tests_parallel.py --js       # also run the JS suite (node)

Every Python test module in the repository is discovered, sorted, and
sharded across worker processes. Each module runs in its own fresh
subprocess (``multiprocessing`` with the ``spawn`` start method) with the
same ``cwd``/``sys.path`` conventions the sequential ``run_tests.py``
suites use, so imports behave identically. Per-module pass/fail and
timing are collected and printed as a summary table; the script exits
non-zero if any module fails.

The sequential ``run_tests.py`` path is untouched; this runner is purely
additive.
"""

import argparse
import datetime
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))

#: Failed runs are persisted here so an agent can read the actual
#: failure output instead of re-running the suite to see it again.
#: Git-ignored; created on demand; only the newest runs are kept.
FAILURE_LOG_DIR = os.path.join(ROOT, ".failed-test-runs")

#: Failure-log run folders older than this are deleted at the start of
#: every run. The window is deliberately short: logs exist so an agent
#: can read a failure immediately after it happens, not days later.
FAILURE_LOG_MAX_AGE_HOURS = 24

#: Matches a run folder name, e.g. ``20261214T164606Z``.
_RUN_DIR_RE = re.compile(r"^(\d{8}T\d{6}Z)$")

#: (module_label, cwd, argv) for one test module. ``module_label`` is
#: relative to ``cwd`` and is what the summary table shows.
Task = tuple  # (label, cwd, argv)


def discover_tasks():
    """Return the sorted list of (label, cwd, argv) tasks.

    Mirrors the per-suite cwd conventions of ``run_tests.py``:

    * ``tests/`` and ``tools/`` are discovered from the repository root
      with ``-t .``.
    * ``ralphman/tests/`` is discovered with ``-s ralphman/tests
      -t ralphman/tests`` from the repository root. (``run_tests.py``
      uses ``-s tests -t tests`` from inside ``ralphman/``, but that
      breaks ``test_migrations``/``test_board_migrations``, which import
      via ``from ralphman import ...`` and need the repo root on the
      path; the top-level-directory form works for every module.)
    * ``ralphman/loop/tests/`` is discovered from the repository root.
    * ``shared/tests/`` is discovered from the repository root.
    """
    tasks = []

    def add(label, cwd, argv):
        tasks.append((label, cwd, argv))

    py = sys.executable

    # tests/ (from repo root)
    for f in sorted(os.listdir(os.path.join(ROOT, "tests"))):
        if f.startswith("test_") and f.endswith(".py"):
            add("tests/" + f[:-3], ROOT,
                [py, "-m", "unittest", "tests." + f[:-3]])

    # tools/ (from repo root)
    for f in sorted(os.listdir(os.path.join(ROOT, "tools"))):
        if f.startswith("test_") and f.endswith(".py"):
            add("tools/" + f[:-3], ROOT,
                [py, "-m", "unittest", "tools." + f[:-3]])

    # shared/tests/ (from repo root)
    for f in sorted(os.listdir(os.path.join(ROOT, "shared", "tests"))):
        if f.startswith("test_") and f.endswith(".py"):
            add("shared/tests/" + f[:-3], ROOT,
                [py, "-m", "unittest", "shared.tests." + f[:-3]])

    # ralphman/tests/ (discovered from the repo root; see discover_tasks
    # docstring for why the cwd differs from run_tests.py's ralphman suite)
    rm_tests = os.path.join(ROOT, "ralphman", "tests")
    for f in sorted(os.listdir(rm_tests)):
        if f.startswith("test_") and f.endswith(".py"):
            add("ralphman/tests/" + f[:-3], ROOT,
                [py, "-m", "unittest", "discover",
                 "-s", os.path.join("ralphman", "tests"),
                 "-t", os.path.join("ralphman", "tests"), "-p", f])

    # ralphman/loop/tests/ (from repo root)
    for f in sorted(os.listdir(os.path.join(ROOT, "ralphman", "loop",
                                            "tests"))):
        if f.startswith("test_") and f.endswith(".py"):
            add("ralphman/loop/tests/" + f[:-3], ROOT,
                [py, "-m", "unittest",
                 "ralphman.loop.tests." + f[:-3]])

    # Deterministic order: sort by label so sharding is reproducible.
    tasks.sort(key=lambda t: t[0])
    return tasks


def shard(tasks, n):
    """Split ``tasks`` into ``n`` balanced shards (round-robin over the
    sorted list). Every task appears exactly once."""
    n = max(1, min(n, len(tasks))) if tasks else 1
    shards = [[] for _ in range(n)]
    for i, task in enumerate(tasks):
        shards[i % n].append(task)
    return [s for s in shards if s]


#: Matches unittest's per-module summary line, e.g.
#: ``Ran 17 tests in 0.312s`` (also ``OK (skipped=1)`` / ``FAILED ...``).
_RAN_RE = re.compile(r"Ran (\d+) tests? in ")


def _count_tests(output):
    """Return the test count parsed from unittest output, or None.

    unittest prints ``Ran N tests in Xs`` on stderr; the last match wins
    (a module that runs nested suites still reports its own total).
    """
    matches = _RAN_RE.findall(output)
    return int(matches[-1]) if matches else None


def _run_one(task):
    """Worker entry point: run one task in a fresh subprocess.

    Returns ``(label, ok, elapsed, output, n_tests)``. Output is captured
    (not interleaved) so failures can be reported per module; ``n_tests``
    is the per-module test count parsed from the unittest summary line
    (None when the output has no such line).
    """
    label, cwd, argv = task
    start = time.monotonic()
    try:
        proc = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        ok = proc.returncode == 0
        output = proc.stdout.decode("utf-8", "replace")
    except OSError as exc:
        ok = False
        output = "could not start: %s" % exc
    return (label, ok, time.monotonic() - start, output,
            _count_tests(output))


def resolve_scan_root() -> str:
    """Tree the static gates walk: ``RALPH_SCAN_ROOT`` (an existing
    directory) ?? ``RALPH_SOURCE_ROOT`` ?? this checkout's root.

    Same rule as ``ralphman.source_root.resolve_scan_root``, reimplemented
    here without a repo import. Worktree mode scans the active tree
    instead of double-walking the checkout copy; with neither env var
    the gates walk the checkout as before.
    """
    env = (os.environ.get("RALPH_SCAN_ROOT") or "").strip()
    if env and os.path.isdir(env):
        return os.path.abspath(env)
    source = (os.environ.get("RALPH_SOURCE_ROOT") or "").strip()
    if source and os.path.isdir(source):
        return os.path.abspath(source)
    return ROOT


def run_parallel(tasks, n):
    """Run ``tasks`` across ``n`` worker processes; returns results list."""
    shards = shard(tasks, n)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(processes=len(shards)) as pool:
        results = pool.map(_run_one, [t for s in shards for t in s])
    # pool.map preserves order, which matches the sorted task order.
    return results


def _safe_name(label):
    """Return ``label`` with path separators replaced, for file names."""
    return label.replace(os.sep, "_").replace("/", "_")


def prune_old_failure_logs(log_dir=FAILURE_LOG_DIR,
                           max_age_hours=FAILURE_LOG_MAX_AGE_HOURS):
    """Delete failure-log run folders older than ``max_age_hours``.

    Age comes from the folder name (the UTC timestamp), so no file
    stats are needed. Folders whose names do not match the timestamp
    pattern are left alone. Best-effort: errors are reported on the
    console and never block the test run.
    """
    try:
        cutoff = datetime.datetime.now(datetime.UTC) - datetime.timedelta(
            hours=max_age_hours)
        for name in os.listdir(log_dir):
            match = _RUN_DIR_RE.match(name)
            if not match:
                continue
            path = os.path.join(log_dir, name)
            if not os.path.isdir(path):
                continue
            try:
                when = datetime.datetime.strptime(
                    name, "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.UTC)
            except ValueError:
                continue
            if when < cutoff:
                shutil.rmtree(path, ignore_errors=True)
    except OSError as exc:
        print("failure-log cleanup skipped: %s" % exc, flush=True)


def write_failure_logs(results, failed, js_output, js_ok, js_summary,
                       wall, py_total, log_dir=FAILURE_LOG_DIR,
                       ruff_ok=True, ruff_summary="PASS",
                       semgrep_ok=True, semgrep_summary="PASS"):
    """Persist the failed run's output under ``log_dir/<timestamp>/``.

    Writes one ``<label>.log`` per failed Python module (the captured
    output the runner already has), the JS suite output when it ran,
    and a ``summary.txt`` with the summary table and verdict block.
    Returns the run folder path, or None when nothing was written
    (no failures). Old folders are pruned separately by
    ``prune_old_failure_logs`` at the start of each run.
    """
    if not failed and js_ok and ruff_ok and semgrep_ok:
        return None
    stamp = datetime.datetime.now(datetime.UTC).strftime(
        "%Y%m%dT%H%M%SZ")
    run_dir = os.path.join(log_dir, stamp)
    os.makedirs(run_dir, exist_ok=True)

    for label, ok, _elapsed, output, _count in results:
        if not ok:
            path = os.path.join(run_dir, _safe_name(label) + ".log")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(output)

    if js_output is not None:
        with open(os.path.join(run_dir, "js.log"), "w",
                  encoding="utf-8") as fh:
            fh.write(js_output)

    summary_lines = [
        "VERDICT: %s" % ("PASS" if not failed and js_ok and ruff_ok
                         and semgrep_ok else "FAIL"),
        "python: %d modules, %d tests, %d failure(s) (wall %.2fs)"
        % (len(results), py_total, len(failed), wall),
        "js:     %s" % js_summary,
        "ruff:   %s" % ruff_summary,
        "semgrep: %s" % semgrep_summary,
        "failed: %s" % (", ".join(failed) if failed else "none"),
        "",
    ]
    lines, _failed = format_summary(results)
    summary_lines.extend(lines)
    with open(os.path.join(run_dir, "summary.txt"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(summary_lines) + "\n")

    return run_dir


def format_summary(results):
    """Return (lines, failed_labels) for the summary table.

    Each row shows the module label, PASS/FAIL, the per-module test
    count (when parseable), and the elapsed time. The total row carries
    the summed test count so a single grep can confirm the whole run.
    """
    lines = []
    failed = []
    width = max([len(r[0]) for r in results] + [len("total")])
    n_tests = 0
    for label, ok, elapsed, _out, count in results:
        status = "PASS" if ok else "FAIL"
        count_str = "%4d tests" % count if count is not None else ""
        if count:
            n_tests += count
        lines.append("%-*s %-8s %s %6.2fs" % (width, label, status,
                                              count_str, elapsed))
        if not ok:
            failed.append(label)
    total = sum(r[2] for r in results)
    lines.append("-" * (width + 26))
    lines.append("%-*s %-8s %4d tests %6.2fs" % (width, "total",
                                                 "FAIL" if failed else "PASS",
                                                 n_tests, total))
    return lines, failed


def main():
    parser = argparse.ArgumentParser(
        description="Run the repository's Python test suites in parallel.")
    parser.add_argument("-j", "--jobs", type=int, default=None,
                        help="number of worker processes "
                             "(default: os.cpu_count())")
    parser.add_argument("-k", "--filter", action="append", default=[],
                        help="only run modules whose label contains this "
                             "string (repeatable)")
    parser.add_argument("--js", action="store_true",
                        help="also run the JS suite via node (sequentially, "
                             "after the Python modules)")
    parser.add_argument("--list", action="store_true",
                        help="list the discovered modules and exit")
    parser.add_argument("--no-ruff", action="store_true",
                        help="skip the ruff static-analysis gate")
    args = parser.parse_args()

    tasks = discover_tasks()
    if args.filter:
        needles = [f.lower() for f in args.filter]
        tasks = [t for t in tasks
                 if any(n in t[0].lower() for n in needles)]

    if args.list:
        for label, _cwd, _argv in tasks:
            print(label)
        return 0

    if not tasks:
        print("no modules match; available filters see --list")
        return 2

    # Housekeeping: delete failure-log folders older than a day, so
    # they cannot pile up. Best-effort; never blocks the run.
    prune_old_failure_logs()

    # Static-analysis gates: ruff and semgrep check the whole repo before
    # any test module runs. Findings are real failures of the same
    # contract the tests enforce (the codebase's conventions are
    # mechanically enforced, not just documented), so they fail the
    # verdict.
    ruff_ok = True
    ruff_summary = "skipped (--no-ruff)" if args.no_ruff else "PASS"
    semgrep_ok = True
    semgrep_summary = "skipped (--no-ruff)" if args.no_ruff else "PASS"
    if not args.no_ruff:
        # Each gate resolves the scan root independently (semgrep via
        # its wrapper, ruff here) — see :func:`resolve_scan_root`.
        ruff_argv = [sys.executable, "-m", "ruff", "check", "."]
        try:
            ruff_proc = subprocess.run(ruff_argv, cwd=resolve_scan_root(),
                                       capture_output=True, text=True)
        except OSError as exc:
            # A missing tool is a setup problem, not a code problem:
            # report it and fail loudly rather than silently skipping
            # the gate (a silently-skipped gate rots).
            print("[ruff] could not run: %s" % exc, flush=True)
            ruff_ok = False
            ruff_summary = "FAIL (ruff not runnable)"
        else:
            ruff_out = (ruff_proc.stdout or "") + (ruff_proc.stderr or "")
            if ruff_proc.returncode != 0:
                ruff_ok = False
                ruff_summary = "FAIL"
                print("\n=== FAIL: ruff ===", flush=True)
                print(ruff_out, flush=True)
            else:
                print("[ruff] clean", flush=True)

        # Semgrep: the repo's convention rules (.semgrep/rules) plus the
        # rule-fixture tests (.semgrep/tests), so a broken rule cannot
        # pass silently. The wrapper calls semgrep's CLI in-process
        # because the package removed its `python -m semgrep` entry
        # point in 1.38.0 and the console script is not on PATH.
        semgrep_argv = [sys.executable,
                        os.path.join("tools", "semgrep_run.py")]
        try:
            semgrep_proc = subprocess.run(semgrep_argv, cwd=ROOT,
                                          capture_output=True, text=True)
        except OSError as exc:
            print("[semgrep] could not run: %s" % exc, flush=True)
            semgrep_ok = False
            semgrep_summary = "FAIL (semgrep not runnable)"
        else:
            semgrep_out = ((semgrep_proc.stdout or "")
                           + (semgrep_proc.stderr or ""))
            if semgrep_proc.returncode != 0:
                semgrep_ok = False
                semgrep_summary = "FAIL"
                print("\n=== FAIL: semgrep ===", flush=True)
                print(semgrep_out, flush=True)
            else:
                print("[semgrep] clean", flush=True)

    n = args.jobs if args.jobs else (os.cpu_count() or 1)
    print("running %d modules on %d workers" % (len(tasks), n), flush=True)
    wall_start = time.monotonic()
    results = run_parallel(tasks, n)
    wall = time.monotonic() - wall_start

    # Print captured output for failures first, then the summary table.
    failures = [r for r in results if not r[1]]  # (label, ok, elapsed, out, n)
    for label, _ok, _elapsed, output, _count in failures:
        print("\n=== FAIL: %s ===" % label, flush=True)
        print(output, flush=True)

    print("\n" + "=" * 60)
    print("summary")
    print("=" * 60)
    lines, failed = format_summary(results)
    print("\n".join(lines))
    print("wall time: %.2fs (sequential sum: %.2fs)"
          % (wall, sum(r[2] for r in results)))

    # The JS suite runs before the verdict block so the block is the
    # last thing printed: one tail window captures the whole verdict.
    py_total = sum(r[4] for r in results if r[4])
    js_ok = True
    js_summary = "skipped"
    js_files = 0
    js_failed = 0
    js_output = None
    if args.js:
        if shutil.which("node") is None:
            print("[js] skipped: node is not on PATH")
            js_summary = "skipped"
        else:
            print("\n=== js ===", flush=True)
            proc = subprocess.run(
                ["node", os.path.join("ralphman", "tests", "run-all.js")],
                cwd=ROOT, capture_output=True, text=True)
            print(proc.stdout, end="", flush=True)
            if proc.stderr:
                print(proc.stderr, end="", flush=True)
            js_output = (proc.stdout or "") + (proc.stderr or "")
            js_ok = proc.returncode == 0
            js_summary = "PASS" if js_ok else "FAIL"
            # Parse the machine-readable totals line run-all.js prints.
            for line in (proc.stdout or "").splitlines():
                if line.startswith("JS_TOTALS"):
                    for part in line.split()[1:]:
                        key, _, value = part.partition("=")
                        if key == "files":
                            js_files = int(value)
                        elif key == "failed":
                            js_failed = int(value)

    # Persist the failure output so the next run does not have to
    # re-run the suite to see what failed. Best-effort: a failure to
    # write logs must never change the verdict or exit code.
    log_dir = None
    try:
        log_dir = write_failure_logs(results, failed, js_output, js_ok,
                                     js_summary, wall, py_total,
                                     ruff_ok=ruff_ok, ruff_summary=ruff_summary,
                                     semgrep_ok=semgrep_ok,
                                     semgrep_summary=semgrep_summary)
    except OSError as exc:
        print("could not write failure logs: %s" % exc, flush=True)

    # One unambiguous verdict block for humans and agents alike: the
    # per-module output is captured (not echoed on success), so this is
    # the only place the Python test totals appear. It is the last thing
    # printed, so a single tail window captures the whole verdict.
    print("\n" + "=" * 60)
    print("VERDICT: %s" % ("PASS" if not failed and js_ok and ruff_ok
                           and semgrep_ok else "FAIL"))
    print("python: %d modules, %d tests, %d failure(s) (wall %.2fs)"
          % (len(results), py_total, len(failed), wall))
    if js_summary == "skipped":
        print("js:     skipped (node not on PATH)")
    else:
        print("js:     %d files, %d failed" % (js_files, js_failed))
    print("ruff:    %s" % ruff_summary)
    print("semgrep: %s" % semgrep_summary)
    if failed:
        print("failed: %s" % ", ".join(failed))
        print("        (per-module output above, under '=== FAIL: ...')")
    else:
        print("failed: none")
    if log_dir:
        rel = os.path.relpath(log_dir, ROOT)
        print("logs:   %s/" % rel.replace(os.sep, "/"))
        if failed:
            print("        re-run just the failed module(s) with:")
            print("          python run_tests_parallel.py -k %s" % failed[0])
    print("=" * 60)
    return 0 if not failed and js_ok and ruff_ok and semgrep_ok else 1


if __name__ == "__main__":
    sys.exit(main())
