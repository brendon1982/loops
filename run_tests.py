#!/usr/bin/env python3
"""Run the repository's Python and JavaScript test suites.

By default this delegates to ``run_tests_parallel.py``, which shards
every Python test module across worker processes (one per CPU core).
Pass ``--sequential`` to run the suites one at a time in this process
instead (useful when debugging a single failing suite).

Usage:
    python run_tests.py                 # everything, in parallel
    python run_tests.py --sequential    # everything, suite by suite
    python run_tests.py --python-only   # skip the JS client suite
    python run_tests.py --js-only       # only the JS client suite
    python run_tests.py ralphman        # only suites whose name matches
                                        # (suite names are unchanged)
    python run_tests.py -v              # verbose unittest output
    python run_tests.py --list          # show the suite names and exit

Suites
------
Each suite's ``unittest discover`` recursion picks up test modules in
subfolders of its tree; the parallel runner's subfolder convention
(dotted modules under an ``__init__.py`` package; ``src/ralphman/tests``
per-file discover) applies here too. ``src/ralphman/tests`` is discovered
from the repo root in both modes: ``-s src/ralphman/tests -t
src/ralphman/tests``, because modules there import via ``from ralphman
import ...`` and need the repo root on the path. ``src/`` itself joins
``PYTHONPATH`` for every suite subprocess, so the flat production names
(``paths``, ``board``, ``shared``, ...) resolve under the src layout.
``tests``        Loop-program tests (progress, main, normalize,
                 network guard). Discovered from the repository root.
``tools``        ``tools/`` test modules (discovered from the repository root).
``ralphman``     Web UI server tests (``src/ralphman/tests/``).
``loop``        The v2 loop's tests (``src/ralphman/loop/tests/``),
                 discovered from the repository root.
``js``           Client-side behaviour tests, run via
                 ``node src/ralphman/tests/run-all.js``. Skipped
                 automatically when ``node`` is not on PATH.

Each suite is timed and reported separately, and the script exits non-zero
if any suite fails, so it is safe to use as a pre-commit check.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))

#: The src-layout directory: ``src/`` itself joins ``sys.path`` for every
#: test module, so the flat production names (``paths``, ``board``,
#: ``shared``, ``events_log``, ...) resolve exactly as they did when the
#: trees lived at the repository root. This is the single place the
#: compatibility entry is added (runners own it; per-file sys.path hacks
#: are untouched legacy and keep working on top of it).
SRC_DIR = os.path.join(ROOT, "src")

#: The parallel runner this script delegates to by default.
PARALLEL_RUNNER = os.path.join(ROOT, "run_tests_parallel.py")

#: (name, kind, cwd, argv) -- ``kind`` is "unittest" or "node".
SUITES = [
    ("tests", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", "tests", "-t", ".", "-p", "test_*.py"]),
    ("tools", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", "tools", "-t", ".", "-p", "test_*.py"]),
    ("ralphman", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", os.path.join("src", "ralphman", "tests"),
      "-t", os.path.join("src", "ralphman", "tests"), "-p", "test_*.py"]),
    ("loop", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", os.path.join("src", "ralphman", "loop", "tests"), "-t", ".",
      "-p", "test_*.py"]),
    ("js", "node", ROOT,
     ["node", os.path.join("src", "ralphman", "tests", "run-all.js")]),
]


def _suite_env():
    """The child environment: the src-layout roots prepended to
    ``PYTHONPATH``.

    One place adds the compatibility entries for every suite subprocess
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


def run_suite(name, kind, cwd, argv, verbose):
    """Run one suite; returns (name, ok, elapsed_seconds, skipped)."""
    if kind == "node" and shutil.which("node") is None:
        print("[js] skipped: node is not on PATH")
        return (name, True, 0.0, True)

    if verbose and kind == "unittest":
        argv = [a for a in argv if a != "-v"] + ["-v"]

    start = time.monotonic()
    print("\n=== %s ===" % name, flush=True)
    try:
        proc = subprocess.run(argv, cwd=cwd, env=_suite_env())
        ok = proc.returncode == 0
    except OSError as exc:
        print(f"[{name}] could not start: {exc}")
        return (name, False, time.monotonic() - start, False)
    return (name, ok, time.monotonic() - start, False)


def delegate_to_parallel(argv):
    """Hand the given arguments to ``run_tests_parallel.py``.

    Returns the parallel runner's exit code.
    """
    cmd = [sys.executable, PARALLEL_RUNNER] + argv
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=_suite_env())
    except OSError as exc:
        print("could not start the parallel runner: %s" % exc)
        return 1
    return proc.returncode


def main():
    parser = argparse.ArgumentParser(
        description="Run the repository test suites (parallel by default).")
    parser.add_argument(
        "filters", nargs="*",
        help="only run suites whose name contains one of these strings")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="pass -v through to unittest")
    parser.add_argument("--python-only", action="store_true",
                        help="skip the JavaScript client suite")
    parser.add_argument("--js-only", action="store_true",
                        help="run only the JavaScript client suite")
    parser.add_argument("--list", action="store_true",
                        help="list the suite names and exit")
    parser.add_argument("--sequential", action="store_true",
                        help="run the suites one at a time in this process "
                             "instead of delegating to the parallel runner")
    parser.add_argument("-j", "--jobs", type=int, default=None,
                        help="number of parallel workers (passed through "
                             "to the parallel runner; default: one per core)")
    parser.add_argument("--no-ruff", action="store_true",
                        help="skip the ruff static-analysis gate (parallel "
                             "path only)")
    args = parser.parse_args()

    if not args.sequential and not args.js_only:
        # Default path: delegate to the parallel runner. Translate the
        # flags this script accepts onto the runner's interface. The
        # parallel runner only runs the JS suite when asked, so the
        # default (everything) passes --js unless --python-only is set.
        # ``--js-only`` has no parallel equivalent and falls through to
        # the sequential path below.
        forwarded = []
        if args.list:
            forwarded += ["--list"]
        if args.jobs is not None:
            forwarded += ["-j", str(args.jobs)]
        if args.no_ruff:
            forwarded += ["--no-ruff"]
        if not args.python_only:
            forwarded += ["--js"]
        for f in args.filters:
            forwarded += ["-k", f]
        rc = delegate_to_parallel(forwarded)
        if rc == 2 and args.filters:
            # The parallel runner only knows Python module labels, so a
            # filter like ``js`` matches nothing there. Retry on the
            # sequential path, whose suite names include ``js``, so the
            # obvious invocation ``run_tests.py js`` does what it says.
            print("(no python modules match; retrying on the sequential "
                  "path in case a suite name matches)", flush=True)
            return run_sequential(args)
        return rc

    if args.list:
        for name, kind, _cwd, _argv in SUITES:
            print("%-10s %s" % (name, kind))
        return 0

    return run_sequential(args)


def run_sequential(args):
    """Run the selected suites one at a time in this process.

    Returns the process exit code (0 = all selected suites passed).
    """
    selected = SUITES
    if args.python_only:
        selected = [s for s in SUITES if s[0] != "js"]
    elif args.js_only:
        selected = [s for s in SUITES if s[0] == "js"]
    if args.filters:
        needles = [f.lower() for f in args.filters]
        selected = [s for s in selected
                    if any(n in s[0].lower() for n in needles)]

    if not selected:
        print("no suites match; available: %s"
              % ", ".join(s[0] for s in SUITES))
        return 2

    results = []
    for name, kind, cwd, argv in selected:
        results.append(run_suite(name, kind, cwd, argv, args.verbose))

    print("\n" + "=" * 60)
    print("summary")
    print("=" * 60)
    failed = []
    for name, ok, elapsed, skipped in results:
        status = "skipped" if skipped else ("PASS" if ok else "FAIL")
        print("%-10s %-8s %6.2fs" % (name, status, elapsed))
        if not ok:
            failed.append(name)

    total = sum(e for _n, _o, e, _s in results)
    print("-" * 60)
    print("%-10s %-8s %6.2fs" % ("total", "FAIL" if failed else "PASS", total))

    if failed:
        print("\nfailed suites: %s" % ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
