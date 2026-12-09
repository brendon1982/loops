#!/usr/bin/env python3
"""Run the repository's Python and JavaScript test suites.

Usage:
    python run_tests.py                 # everything (python + js)
    python run_tests.py --python-only   # skip the JS client suite
    python run_tests.py --js-only       # only the JS client suite
    python run_tests.py ralphman        # only suites whose name matches
    python run_tests.py -v              # verbose unittest output
    python run_tests.py --list          # show the suite names and exit

Suites
------
``tests``        Loop-program tests (duplicates, progress, main, normalize,
                 network guard). Discovered from the repository root.
``feeder``       ``test_ralph_feeder.py`` at the repository root.
``tools``        ``tools/test_tools.py`` and ``tools/test_intent.py``.
``ralphman``     Web UI server tests. Discovered from inside
                 ``ralphman/`` because that directory is not an
                 importable package.
``loop``        The v2 loop's tests (``ralphman/loop/tests/``),
                 discovered from the repository root.
``js``           Client-side behaviour tests, run via
                 ``node ralphman/tests/run-all.js``. Skipped automatically
                 when ``node`` is not on PATH.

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

#: (name, kind, cwd, argv) -- ``kind`` is "unittest" or "node".
SUITES = [
    ("tests", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", "tests", "-t", ".", "-p", "test_*.py"]),
    ("feeder", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "test_ralph_feeder", "-v"]),
    ("tools", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", "tools", "-t", ".", "-p", "test_*.py"]),
    ("ralphman", "unittest", os.path.join(ROOT, "ralphman"),
     [sys.executable, "-m", "unittest", "discover",
      "-s", "tests", "-t", "tests", "-p", "test_*.py"]),
    ("loop", "unittest", ROOT,
     [sys.executable, "-m", "unittest", "discover",
      "-s", os.path.join("ralphman", "loop", "tests"), "-t", ".",
      "-p", "test_*.py"]),
    ("js", "node", ROOT,
     ["node", os.path.join("ralphman", "tests", "run-all.js")]),
]


def run_suite(name, kind, cwd, argv, verbose):
    """Run one suite; returns (name, ok, elapsed_seconds, skipped)."""
    if kind == "node" and shutil.which("node") is None:
        print("[js] skipped: node is not on PATH")
        return (name, True, 0.0, True)

    if verbose and kind == "unittest":
        # ``-v`` is already baked into the feeder suite; avoid duplicating.
        argv = [a for a in argv if a != "-v"] + ["-v"]

    start = time.monotonic()
    print("\n=== %s ===" % name, flush=True)
    try:
        proc = subprocess.run(argv, cwd=cwd)
        ok = proc.returncode == 0
    except OSError as exc:
        print("[{}] could not start: {}".format(name, exc))
        return (name, False, time.monotonic() - start, False)
    return (name, ok, time.monotonic() - start, False)


def main():
    parser = argparse.ArgumentParser(
        description="Run the repository test suites.")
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
    args = parser.parse_args()

    if args.list:
        for name, kind, _cwd, _argv in SUITES:
            print("%-10s %s" % (name, kind))
        return 0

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