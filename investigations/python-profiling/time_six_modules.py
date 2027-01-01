"""Time the six target test modules in ralphman/tests/ separately.

Usage: python investigations/time_six_modules.py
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

NAMES = [
    "test_board_api",
    "test_coordinator",
    "test_features_api",
    "test_scheduler",
    "test_pipeline_api",
    "test_chat_endpoints",
    "test_coordinator_api",
]

total = 0.0
rows = []
for name in NAMES:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName(name)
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
