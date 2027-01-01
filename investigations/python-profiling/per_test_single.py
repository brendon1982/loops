#!/usr/bin/env python3
"""Per-test wall-clock timing for one ralphman test module (fresh process).

Invoked by per_test_driver.py, once per module, so no state accumulates
across modules (the parallel runner uses the same isolation model).
Each test runs through a one-test TestSuite so setUpClass/setUp/
tearDown/tearDownClass fixtures execute exactly as under
``python -m unittest``. Prints one CSV line per test, flushed
immediately so partial results survive a kill.

Usage:
    python investigations/python-profiling/per_test_single.py <module_name>
"""

import io
import os
import sys
import time
import unittest

# Script lives at investigations/python-profiling/ -> three levels up.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
TESTS = os.path.join(ROOT, "ralphman", "tests")
# Match run_tests_parallel.py: cwd = repo root, top-level dir =
# ralphman/tests. Modules import ``from ralphman import ...`` and
# ``from shared.network_guard import ...`` (both need repo root);
# bare module names resolve via the start dir on sys.path.
# nosemgrep: no-sys-path-mutation -- throwaway investigation harness predating the src-layout conversion; not worth churn on a dead script.
sys.path.insert(0, ROOT)  # nosemgrep: no-sys-path-mutation
sys.path.insert(0, TESTS)  # nosemgrep: no-sys-path-mutation
os.chdir(ROOT)


class _QuietResult(unittest.TestResult):
    """Swallows test output so it can't interleave with our CSV lines."""

    def __init__(self):
        super().__init__()
        self._stdout, self._stderr = sys.stdout, sys.stderr
        sys.stdout = io.StringIO()
        sys.stderr = io.StringIO()

    def restore(self):
        sys.stdout, sys.stderr = self._stdout, self._stderr


def flatten(suite):
    out = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            out.extend(flatten(item))
        else:
            out.append(item)
    return out


def main():
    module = sys.argv[1]
    # Bare names (e.g. "test_turns") resolve via ralphman/tests on
    # sys.path; dotted names ("ralphman.tests.test_turns") work too.
    if "." not in module:
        module = f"ralphman.tests.{module}"
    suite = unittest.TestLoader().loadTestsFromName(module)
    for test in flatten(suite):
        # getattr-based: direct cls.__name__ access proved unreliable in
        # some Python 3.15 builds for classes from imported modules.
        cls = test.__class__
        name = getattr(cls, "__name__", "Unknown")
        mod = getattr(cls, "__module__", "unknown")
        # Run through a one-test suite so class/module fixtures execute
        # (TestSuite.run handles _handleClassSetUp etc.).
        one = unittest.TestSuite([test])
        result = _QuietResult()
        t0 = time.perf_counter()
        try:
            one.run(result)
        finally:
            result.restore()
        elapsed = time.perf_counter() - t0
        errors = len(result.errors) + len(result.failures)
        status = "FAIL" if errors else "ok"
        print(f"{elapsed:.4f},{mod},{name},"
              f"{getattr(test, '_testMethodName', '?')},{status}",
              flush=True)


if __name__ == "__main__":
    main()
