#!/usr/bin/env python3
"""Per-test wall-clock profiler for the ralphman suite.

Unlike cProfile, this measures REAL wall-clock time per test (the thing
that actually matters for "where is the time going"), because the suite
is dominated by thread blocking that cProfile attributes to C-level
frames. It:

  1. Discovers every test in the ralphman suite (same discovery the
     runner uses: -s tests -t tests, cwd=ralphman/).
  2. Times each test's wall-clock duration with a monkeypatched
     unittest result.
  3. Prints the slowest N tests and aggregates wall time by test module
     and by top-level test class.

Usage:
    python investigations/python-profiling/per_test_profile.py [--top N] [--out FILE]
"""

import argparse
import cProfile
import io
import os
import pstats
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
RALPHMAN = os.path.join(ROOT, "ralphman")

# Match run_tests.py's ralphman suite discovery exactly.
# nosemgrep: no-sys-path-mutation -- throwaway investigation harness predating the src-layout conversion; not worth churn on a dead script.
sys.path.insert(0, RALPHMAN)  # nosemgrep: no-sys-path-mutation
os.chdir(RALPHMAN)
DISCOVER_TOP = "tests"


class TimingRunner:
    """Times each test individually by running them one at a time."""

    def __init__(self, suite):
        self.suite = suite
        self.timings = []

    def run(self):
        flat = _flatten(self.suite)
        for test in flat:
            t0 = time.perf_counter()
            result = unittest.TextTestResult(
                io.StringIO(), io.StringIO(), False)
            # Use a minimal result to avoid output noise.
            result = _QuietResult()
            test(result)
            elapsed = time.perf_counter() - t0
            cls = test.__class__
            self.timings.append((
                elapsed,
                cls.__module__,
                cls.__name__,
                getattr(test, "_testMethodName", "?"),
            ))
        return self.timings


class _QuietResult(unittest.TestResult):
    def __init__(self):
        super().__init__()
        # silence stdout noise from tests that print


def _flatten(suite):
    """Yield every individual TestCase in a suite, depth first."""
    out = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            out.extend(_flatten(item))
        else:
            out.append(item)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--out", default=os.path.join(HERE, "per_test_times.csv"))
    args = ap.parse_args()

    t_start = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.discover("tests", top_level_dir=DISCOVER_TOP,
                            pattern="test_*.py")
    discover_s = time.perf_counter() - t_start

    runner = TimingRunner(suite)
    run_s = time.perf_counter()
    timings = runner.run()
    run_s = time.perf_counter() - run_s

    timings.sort(reverse=True)
    total = sum(t[0] for t in timings)

    # Write CSV.
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("seconds,module,class,test\n")
        for sec, mod, cls, name in timings:
            f.write(f"{sec:.4f},{mod},{cls},{name}\n")

    print(f"\n=== ralphman suite: {len(timings)} tests, "
          f"{total:.1f}s measured (wall {run_s:.1f}s incl overhead), "
          f"discover {discover_s:.1f}s ===\n")

    print(f"--- {args.top} slowest individual tests ---")
    for sec, mod, cls, name in timings[:args.top]:
        print(f"{sec:7.2f}s  {cls}.{name}")

    # Aggregate by module.
    by_mod = {}
    for sec, mod, cls, name in timings:
        by_mod[mod] = by_mod.get(mod, 0.0) + sec
    print("\n--- wall time by test module (slowest first) ---")
    for mod, sec in sorted(by_mod.items(), key=lambda kv: -kv[1])[:25]:
        print(f"{sec:7.2f}s  {mod}")

    # Aggregate by class.
    by_cls = {}
    for sec, mod, cls, name in timings:
        by_cls[cls] = by_cls.get(cls, 0.0) + sec
    print("\n--- wall time by test class (slowest first) ---")
    for cls, sec in sorted(by_cls.items(), key=lambda kv: -kv[1])[:25]:
        print(f"{sec:7.2f}s  {cls}")

    # Distribution.
    print("\n--- distribution ---")
    buckets = [(0, 0.05), (0.05, 0.1), (0.1, 0.5), (0.5, 1.0),
               (1.0, 5.0), (5.0, float("inf"))]
    for lo, hi in buckets:
        n = sum(1 for s, *_ in timings if lo <= s < hi)
        wt = sum(s for s, *_ in timings if lo <= s < hi)
        label = f"{lo}-{hi}s" if hi != float("inf") else f">{lo}s"
        print(f"  {label:12} : {n:4d} tests, {wt:7.2f}s total")


if __name__ == "__main__":
    main()
