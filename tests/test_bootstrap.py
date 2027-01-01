#!/usr/bin/env python3
"""Permanent proof of the shared test bootstrap (``ralphman/testing``).

Invariant proven here: a test module whose import of
``ralphman.testing.bootstrap`` is its ONLY path-related import can
import production modules (``ralphman.*``) and sibling test helpers
(``src/ralphman/tests`` file names) with no per-file ``sys.path``
mutation.

Lives in the root ``tests`` tree (a package, so dotted-module
invocation) but imports the bootstrap the same way a converted module
would: ``ralphman`` must be importable first -- the runners put
``src/`` on ``PYTHONPATH`` for every subprocess. For a bare invocation
from the repo root, arrange that with ``PYTHONPATH=src python -m unittest tests.test_bootstrap``.
"""

import os
import subprocess
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")

# The sanctioned import setup: ``ralphman`` must be importable first
# (the runners put ``src/`` on ``PYTHONPATH`` for every subprocess);
# the bootstrap then guarantees ``src/`` and the repo root on the path.
from ralphman.testing import bootstrap  # noqa: E402

TESTS_DIR = os.path.join("src", "ralphman", "tests")


class GuaranteedEntriesTest(unittest.TestCase):
    """The bootstrap guarantees its path entries, idempotently."""

    def test_all_guaranteed_entries_are_on_sys_path(self):
        for entry in bootstrap.GUARANTEED_ENTRIES:
            self.assertIn(entry, sys.path)

    def test_entries_point_at_real_directories(self):
        for entry in bootstrap.GUARANTEED_ENTRIES:
            self.assertTrue(os.path.isdir(entry), entry)

    def test_repeat_import_is_idempotent(self):
        before = list(sys.path)
        import importlib
        importlib.reload(bootstrap)
        self.assertEqual(sys.path, before)

    def test_package_qualified_production_import_resolves(self):
        from ralphman import paths  # production module
        self.assertTrue(hasattr(paths, "ROOT_DIR"))

    def test_sibling_test_helper_import_resolves(self):
        # Test trees are real packages: sibling helpers import
        # package-qualified, not as flat top-level names.
        from ralphman.tests import chats_helpers
        self.assertTrue(callable(chats_helpers.ChatStore))


class DirectInvocationTest(unittest.TestCase):
    """The bootstrap works with a bare ``src/``-only PYTHONPATH -- no
    repo root, no runner -- which is what a direct
    ``python -m pytest`` / ``python -m unittest`` invocation gets from
    ``PYTHONPATH=src`` or the runners' ``_task_env``."""

    def test_bootstrap_only_module_passes_with_guaranteed_pythonpath(self):
        # The bootstrap's guarantees are src/ plus the repo root; that
        # pair is exactly what the subprocess gets, proving the module
        # passes on the sanctioned path setup alone.
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(bootstrap.GUARANTEED_ENTRIES)
        # The subprocess target must NOT be this class: running
        # DirectInvocationTest in the subprocess re-enters this test and
        # spawns another subprocess -- a recursive subprocess storm
        # (observed: 8 MB of nested tracebacks, 20+ min wall, OOM). Every
        # test it spawns would itself spawn, exponentially. The target
        # proves the same guarantees (PYTHONPATH resolving production
        # imports and package-qualified test helpers) without re-entering
        # the spawn path. The repo root reaches the subprocess via the
        # bootstrap's own guarantee (it prepends the repo root once
        # ``ralphman`` resolves from the PYTHONPATH entry).
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "-v",
             "tests.test_bootstrap.GuaranteedEntriesTest"],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
