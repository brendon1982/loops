"""Profile each of the six target test modules and print top costs.

Usage: python investigations/python-profiling/profile_six_modules.py [module ...]
Defaults to all six target modules. Read-only w.r.t. the test suite.
"""
import cProfile
import io
import os
import pstats
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RM = os.path.join(ROOT, "ralphman")
# nosemgrep: no-sys-path-mutation -- throwaway investigation harness predating the src-layout conversion; converting it to package-qualified imports is churn on a dead script.
sys.path.insert(0, os.path.join(RM, "tests"))  # nosemgrep: no-sys-path-mutation
sys.path.insert(0, ROOT)  # nosemgrep: no-sys-path-mutation
sys.path.insert(0, os.path.join(RM, "migrations"))  # nosemgrep: no-sys-path-mutation

DEFAULT = [
    "test_board_api",
    "test_coordinator",
    "test_features_api",
    "test_scheduler",
    "test_pipeline_api",
    "test_chat_endpoints",
]

names = sys.argv[1:] or DEFAULT

for name in names:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName(name)
    pr = cProfile.Profile()
    pr.enable()
    unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    pr.disable()
    print("=" * 70)
    print("MODULE:", name)
    s = io.StringIO()
    pstats.Stats(pr, stream=s).sort_stats("tottime").print_stats(18)
    print(s.getvalue())
