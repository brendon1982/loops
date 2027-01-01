#!/usr/bin/env python3
"""Read-only profiling harness: run the Python test suites under cProfile.

Discovers the same unittest suites ``run_tests.py --sequential`` would run,
but executes each discovery+run in-process inside ``cProfile`` so the
profile covers the whole suite (import + test execution), then writes one
pstat file per suite plus a combined one. Nothing in the repo is modified.

Usage:
    python profile_tests.py [suite ...]     # e.g. tests tools ralphman loop
"""

import cProfile
import io
import os
import pstats
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

SUITES = [
    ("tests", ROOT, "tests", "."),
    ("tools", ROOT, "tools", "."),
    ("ralphman", os.path.join(ROOT, "ralphman"), "tests", "tests"),
    ("loop", ROOT, os.path.join("ralphman", "loop", "tests"), "."),
]

OUT_DIR = os.path.join(HERE, "profile")


def discover(cwd, pattern, top_level):
    saved_cwd = os.getcwd()
    saved_path = list(sys.path)
    try:
        os.chdir(cwd)
        for entry in (os.getcwd(), top_level):
            if entry not in sys.path:
                sys.path.insert(0, entry)  # nosemgrep: no-sys-path-mutation
        loader = unittest.TestLoader()
        return loader.discover(start_dir=pattern, top_level_dir=top_level)
    finally:
        os.chdir(saved_cwd)
        sys.path[:] = saved_path


def run_suite(name, cwd, pattern, top_level, out_dir):
    start = time.monotonic()
    stream = io.StringIO()
    profiler = cProfile.Profile()
    try:
        profiler.enable()
        suite = discover(cwd, pattern, top_level)
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)
        result = runner.run(suite)
        profiler.disable()
    finally:
        sys.path[:] = [p for p in sys.path]

    elapsed = time.monotonic() - start
    path = os.path.join(out_dir, "profile_%s.pstats" % name)
    profiler.dump_stats(path)

    tests = result.testsRun
    failed = len(result.failures) + len(result.errors)
    print("\n--- %s: %d tests, %d failed, %.1fs wall -> %s"
          % (name, tests, failed, elapsed, path), flush=True)

    stats = pstats.Stats(profiler)
    stats.sort_stats("cumulative")
    top = io.StringIO()
    stats.stream = top
    stats.print_stats(25)
    print(top.getvalue(), flush=True)

    return path, (name, tests, failed, elapsed)


def main(argv):
    selected = SUITES
    if argv:
        selected = [s for s in SUITES if s[0] in argv]
        if not selected:
            print("no suites match; available: %s"
                  % ", ".join(s[0] for s in SUITES))
            return 2

    os.makedirs(OUT_DIR, exist_ok=True)
    paths = []
    rows = []
    for name, cwd, pattern, top_level in selected:
        path, row = run_suite(name, cwd, pattern, top_level, OUT_DIR)
        paths.append(path)
        rows.append(row)

    combined = os.path.join(OUT_DIR, "profile_all.pstats")
    stats = pstats.Stats(*paths)
    stats.dump_stats(combined)

    print("\n" + "=" * 70)
    print("suite timings (wall clock, in-process, profiled)")
    print("=" * 70)
    for name, tests, failed, elapsed in rows:
        print("%-10s %5d tests  %3d failed  %8.1fs" % (name, tests, failed,
                                                       elapsed))
    print("-" * 70)
    print("combined pstats: %s" % combined)

    print("\n" + "=" * 70)
    print("top 40 by cumulative time (combined)")
    print("=" * 70)
    stats.stream = sys.stdout
    stats.sort_stats("cumulative")
    stats.print_stats(40)

    print("=" * 70)
    print("top 40 by internal time (combined)")
    print("=" * 70)
    stats.sort_stats("tottime")
    stats.print_stats(40)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
