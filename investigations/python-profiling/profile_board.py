"""Profile ralphman/tests/test_board.py and dump callee/caller detail.

Usage: python investigations/python-profiling/profile_board.py
Run from the repository root. Read-only w.r.t. the test suite.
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

loader = unittest.TestLoader()
suite = loader.discover(os.path.join(RM, "tests"),
                        pattern="test_board.py",
                        top_level_dir=os.path.join(RM, "tests"))
pr = cProfile.Profile()
pr.enable()
unittest.TextTestRunner(stream=io.StringIO()).run(suite)
pr.disable()

ps = pstats.Stats(pr)

print("=== callees of BoardStore.__init__ ===")
for key in ps.stats:
    if key[2].endswith("board.py") and key[1] == "__init__":
        ps.print_callees(key)
        break

print("=== callees of create_card ===")
for key in ps.stats:
    if key[2].endswith("board.py") and key[1] == "create_card":
        ps.print_callees(key)
        break

print("=== callers of registry.connect ===")
for key in ps.stats:
    if key[2].endswith("registry.py") and key[1] == "connect":
        ps.print_callers(key)
        break

print("=== top cumulative ===")
s = io.StringIO()
pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(20)
print(s.getvalue())
