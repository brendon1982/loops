"""Time each test module in ralphman/tests/ separately.

Usage: python investigations/time_ralphman_modules.py
Runs each module in-process, sequentially, and prints per-module wall time.
"""
import io
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RM = os.path.join(ROOT, "ralphman")
# nosemgrep: no-sys-path-mutation -- throwaway investigation harness predating the src-layout conversion; converting it to package-qualified imports is churn on a dead script.
sys.path.insert(0, os.path.join(RM, "tests"))  # nosemgrep: no-sys-path-mutation
sys.path.insert(0, ROOT)  # nosemgrep: no-sys-path-mutation
sys.path.insert(0, os.path.join(RM, "migrations"))  # nosemgrep: no-sys-path-mutation

names = sorted(f[:-3] for f in os.listdir(os.path.join(RM, "tests"))
               if f.startswith("test_") and f.endswith(".py"))

total = 0.0
rows = []
for name in names:
    loader = unittest.TestLoader()
    try:
        suite = loader.loadTestsFromName(name)
    except Exception as exc:  # noqa: BLE001
        rows.append((name, -1.0, "load error: %s" % exc))
        continue
    start = time.monotonic()
    result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    elapsed = time.monotonic() - start
    total += elapsed
    status = "OK" if result.wasSuccessful() else "FAIL"
    rows.append((name, elapsed, "%s (%d tests)" % (status, result.testsRun)))

rows.sort(key=lambda r: -r[1])
print("%-28s %8s  %s" % ("module", "seconds", "status"))
for name, elapsed, status in rows:
    print("%-28s %8.2f  %s" % (name, elapsed, status))
print("-" * 50)
print("%-28s %8.2f" % ("TOTAL", total))
