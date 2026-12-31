#!/usr/bin/env python3
"""Run the repository's Python test suites in parallel across processes.

Usage:
    python run_tests_parallel.py            # N = os.cpu_count() workers
    python run_tests_parallel.py -j 4       # 4 workers
    python run_tests_parallel.py --list     # show the module list and exit
    python run_tests_parallel.py -k board   # only modules matching a filter
    python run_tests_parallel.py --js       # also run the JS suite (node)

Every Python test module in the repository is discovered (recursing
into subfolders of each test tree; see ``run_tests_discovery`` for the
subfolder convention), sorted, and sharded across worker processes.
Each module runs in its own fresh subprocess (``multiprocessing`` with
the ``spawn`` start method) with the same ``cwd``/``sys.path``
conventions the sequential ``run_tests.py`` suites use, so imports
behave identically. Per-module pass/fail and timing are collected and
printed as a summary table; the script exits non-zero if any module
fails.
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

#: The src-layout directory: ``src/`` itself joins ``sys.path``/``PYTHONPATH``
#: for every test-module subprocess (see ``_task_env``), so the flat
#: production names (``paths``, ``board``, ``shared``, ``events_log``, ...)
#: resolve exactly as they did when the trees lived at the repository root.
#: This is the single place the compatibility entry is added; the
#: per-file sys.path hacks in test modules are untouched legacy and keep
#: working on top of it.
SRC_DIR = os.path.join(ROOT, "src")

sys.path.insert(0, ROOT)
import run_tests_discovery  # noqa: E402
import scan_root  # noqa: E402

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

    Discovery recurses into subfolders of every test tree; the
    convention and per-tree cwd rules live in ``run_tests_discovery``
    (module docstring).
    """
    return run_tests_discovery.discover_tasks(ROOT)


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


def _task_env():
    """The child environment: the src-layout roots prepended to
    ``PYTHONPATH``.

    One place adds the compatibility entries for every test subprocess
    (see :data:`SRC_DIR`): ``src/`` makes the dotted ``ralphman.*``
    names importable, and ``src/ralphman/`` makes the flat top-level
    production names (``paths``, ``board``, ``events_log``, ``shared``,
    ...) resolve -- the same dual-root discipline the pre-move layout
    had (repo root + ``ralphman/``). An existing ``PYTHONPATH`` is
    preserved after the prepended entries.
    """
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    parts = [p for p in existing.split(os.pathsep) if p]
    for entry in (SRC_DIR, os.path.join(SRC_DIR, "ralphman")):
        if entry not in parts:
            parts.insert(0, entry)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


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
        proc = subprocess.run(argv, cwd=cwd, env=_task_env(),
                              stdout=subprocess.PIPE,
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

    The precedence rule is owned by ``scan_root`` (repo root, stdlib-
    only like this script); this is a thin delegation with the checkout
    root as fallback. Worktree mode scans the active tree instead of
    double-walking the checkout copy; with neither env var the gates
    walk the checkout as before.
    """
    return scan_root.resolve_scan_root(ROOT)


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


def _apply_filter(tasks, args):
    """Apply ``--list`` vs ``-k`` filter semantics; return (tasks, listing).

    ``--list`` is not a filter: it shows every discovered module (the
    ``listing`` flag tells ``main`` to print and exit).
    """
    if args.list:
        return tasks, True
    if args.filter:
        needles = [f.lower() for f in args.filter]
        tasks = [t for t in tasks
                 if any(n in t[0].lower() for n in needles)]
    return tasks, False


def _run_static_gates(args):
    """Run the ruff and semgrep gates; return their ok/summary flags.

    The gates check the whole repo before any test module runs.
    Findings are real failures of the same contract the tests enforce
    (the codebase's conventions are mechanically enforced, not just
    documented), so they fail the verdict. Each gate resolves the scan
    root independently (semgrep via its wrapper, ruff here) -- see
    :func:`resolve_scan_root`. A missing tool is a setup problem, not a
    code problem: report it and fail loudly rather than silently
    skipping the gate (a silently-skipped gate rots).
    """
    if args.no_ruff:
        return True, "skipped (--no-ruff)", True, "skipped (--no-ruff)"
    results = []
    for name, argv, cwd in (
            ("ruff", [sys.executable, "-m", "ruff", "check", "."],
             resolve_scan_root()),
            # Semgrep: the repo's convention rules (.semgrep/rules) plus
            # the rule-fixture tests (.semgrep/tests), so a broken rule
            # cannot pass silently. The wrapper calls semgrep's CLI
            # in-process because the package removed its
            # `python -m semgrep` entry point in 1.38.0 and the console
            # script is not on PATH.
            ("semgrep", [sys.executable,
                         os.path.join("tools", "semgrep_run.py")], ROOT)):
        try:
            proc = subprocess.run(argv, cwd=cwd, capture_output=True,
                                  text=True)
        except OSError as exc:
            print("[%s] could not run: %s" % (name, exc), flush=True)
            results.append((False, "FAIL (%s not runnable)" % name))
            continue
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode != 0:
            print("\n=== FAIL: %s ===" % name, flush=True)
            print(out, flush=True)
            results.append((False, "FAIL"))
        else:
            print("[%s] clean" % name, flush=True)
            results.append((True, "PASS"))
    (ruff_ok, ruff_summary), (semgrep_ok, semgrep_summary) = results
    return ruff_ok, ruff_summary, semgrep_ok, semgrep_summary


class _JsResult:
    """Outcome of the JS suite (defaults: skipped, not failed)."""

    ok = True
    summary = "skipped"
    output = None
    files = 0
    failed = 0


def _run_js_suite():
    """Run the JS client suite via node; return a :class:`_JsResult`.

    Runs before the verdict block so the block is the last thing
    printed: one tail window captures the whole verdict.
    """
    js = _JsResult()
    if shutil.which("node") is None:
        print("[js] skipped: node is not on PATH")
        js.summary = "skipped"
        return js
    print("\n=== js ===", flush=True)
    proc = subprocess.run(
        ["node", os.path.join("src", "ralphman", "tests", "run-all.js")],
        cwd=ROOT, capture_output=True, text=True)
    print(proc.stdout, end="", flush=True)
    if proc.stderr:
        print(proc.stderr, end="", flush=True)
    js.output = (proc.stdout or "") + (proc.stderr or "")
    js.ok = proc.returncode == 0
    js.summary = "PASS" if js.ok else "FAIL"
    # Parse the machine-readable totals line run-all.js prints.
    for line in (proc.stdout or "").splitlines():
        if line.startswith("JS_TOTALS"):
            for part in line.split()[1:]:
                key, _, value = part.partition("=")
                if key == "files":
                    js.files = int(value)
                elif key == "failed":
                    js.failed = int(value)
    return js


def _print_verdict(results, failed, js, wall, ruff_ok, ruff_summary,
                   semgrep_ok, semgrep_summary, log_dir):
    """Print the final verdict block (the last thing the run prints)."""
    py_total = sum(r[4] for r in results if r[4])
    ok = not failed and js.ok and ruff_ok and semgrep_ok
    print("\n" + "=" * 60)
    print("VERDICT: %s" % ("PASS" if ok else "FAIL"))
    print("python: %d modules, %d tests, %d failure(s) (wall %.2fs)"
          % (len(results), py_total, len(failed), wall))
    if js.summary == "skipped":
        print("js:     skipped (node not on PATH)")
    else:
        print("js:     %d files, %d failed" % (js.files, js.failed))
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
    tasks, tasks_listing = _apply_filter(tasks, args)

    if tasks_listing:
        for label, _cwd, _argv in tasks:
            print(label)
        return 0

    if not tasks:
        print("no modules match; available filters see --list")
        return 2

    # Housekeeping: delete failure-log folders older than a day, so
    # they cannot pile up. Best-effort; never blocks the run.
    prune_old_failure_logs()

    ruff_ok, ruff_summary, semgrep_ok, semgrep_summary = (
        _run_static_gates(args))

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

    js = _run_js_suite() if args.js else _JsResult()

    # Persist the failure output so the next run does not have to
    # re-run the suite to see what failed. Best-effort: a failure to
    # write logs must never change the verdict or exit code.
    log_dir = None
    try:
        log_dir = write_failure_logs(
            results, failed, js.output, js.ok, js.summary, wall,
            sum(r[4] for r in results if r[4]),
            ruff_ok=ruff_ok, ruff_summary=ruff_summary,
            semgrep_ok=semgrep_ok, semgrep_summary=semgrep_summary)
    except OSError as exc:
        print("could not write failure logs: %s" % exc, flush=True)

    # One unambiguous verdict block for humans and agents alike: the
    # per-module output is captured (not echoed on success), so this is
    # the only place the Python test totals appear. It is the last thing
    # printed, so a single tail window captures the whole verdict.
    _print_verdict(results, failed, js, wall, ruff_ok, ruff_summary,
                   semgrep_ok, semgrep_summary, log_dir)
    return 0 if (not failed and js.ok and ruff_ok and semgrep_ok) else 1





if __name__ == "__main__":
    sys.exit(main())
