#!/usr/bin/env python3
"""Driver: run python-profiling/per_test_single.py once per ralphman module.

Collects per-test wall-clock times into python-profiling/per_test_times.csv
and prints the aggregate summary (slowest tests, by module, by class,
distribution). Modules run one per subprocess so memory cannot
accumulate across them.

Usage:
    python investigations/python-profiling/per_test_driver.py [--top N] [--jobs N]
"""

import argparse
import concurrent.futures
import csv
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SINGLE = os.path.join(HERE, "per_test_single.py")
OUT_CSV = os.path.join(HERE, "per_test_times.csv")


def modules():
    tests_dir = os.path.join(ROOT, "ralphman", "tests")
    return sorted(
        f[:-3] for f in os.listdir(tests_dir)
        if f.startswith("test_") and f.endswith(".py")
    )


def run_module(name):
    """Run one module in a fresh process; return (module, [(row...)])."""
    proc = subprocess.run(
        [sys.executable, SINGLE, name],
        capture_output=True, text=True, timeout=600,
    )
    rows = []
    for line in proc.stdout.splitlines():
        parts = line.strip().split(",", 4)
        if len(parts) == 5:
            rows.append(tuple(parts))
    return name, rows, proc.returncode, proc.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    mods = modules()
    print(f"{len(mods)} modules, {args.jobs} workers", flush=True)
    t0 = time.perf_counter()
    all_rows = []
    failures = []
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=args.jobs) as pool:
        futs = {pool.submit(run_module, m): m for m in mods}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            name, rows, rc, err = fut.result()
            done += 1
            if rc != 0 or not rows:
                failures.append(name)
            all_rows.extend(rows)
            if done % 20 == 0:
                print(f"  ...{done}/{len(mods)} modules done "
                      f"({time.perf_counter()-t0:.0f}s)", flush=True)

    # Write CSV.
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["seconds", "module", "class", "test", "status"])
        w.writerows(all_rows)

    timings = [(float(r[0]), r[1], r[2], r[3]) for r in all_rows]
    total = sum(t[0] for t in timings)

    print(f"\n=== {len(timings)} tests in {len(mods)} modules, "
          f"wall {time.perf_counter()-t0:.0f}s, "
          f"sum-of-test-times {total:.1f}s ===")
    if failures:
        print(f"modules with no output / errors: {failures}")

    timings.sort(reverse=True)
    print(f"\n--- {args.top} slowest individual tests ---")
    for sec, mod, cls, name in timings[:args.top]:
        print(f"{sec:7.2f}s  {cls}.{name}")

    by_mod = {}
    for sec, mod, cls, name in timings:
        by_mod[mod] = by_mod.get(mod, 0.0) + sec
    print("\n--- wall time by test module (slowest first) ---")
    for mod, sec in sorted(by_mod.items(), key=lambda kv: -kv[1])[:25]:
        print(f"{sec:7.2f}s  {mod}")

    by_cls = {}
    for sec, mod, cls, name in timings:
        by_cls[cls] = by_cls.get(cls, 0.0) + sec
    print("\n--- wall time by test class (slowest first) ---")
    for cls, sec in sorted(by_cls.items(), key=lambda kv: -kv[1])[:25]:
        print(f"{sec:7.2f}s  {cls}")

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
