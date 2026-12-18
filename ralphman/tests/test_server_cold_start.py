#!/usr/bin/env python3
"""Cold-start regression tests for the server entry path.

The in-process test suite runs warm: earlier-imported modules have
already inserted the repo root on ``sys.path``, so a module that
imports ``shared`` (or any repo-root package) without a correct
bootstrap still passes every test. The failure only appears on a
cold start — a fresh checkout with no ``__pycache__`` and no warm
``sys.path`` — which is exactly how the server was launched in
production. These tests spawn the import path in a clean subprocess
(empty ``PYTHONPATH``, cwd set so no ambient path helps) so a broken
bootstrap fails loudly here instead of at launch time.

Run with:  python -m unittest ralphman.tests.test_server_cold_start -v
"""

import os
import subprocess
import sys
import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)

RALPHMAN_DIR = os.path.abspath(sys_path_hack)


def _cold_python_env():
    """An environment where only the process cwd can seed ``sys.path``.

    ``PYTHONPATH`` is emptied and every inherited entry pointing at
    this repository is dropped, so a cold import succeeds only if the
    code under test bootstraps its own path.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = ""
    env.pop("PYTHONHOME", None)
    return env


class ColdImportTest(unittest.TestCase):
    """The server's module-level imports must resolve from a cold start."""

    def _run_cold(self, code, cwd=RALPHMAN_DIR):
        """Run ``code`` in a clean subprocess; return the CompletedProcess."""
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=cwd, env=_cold_python_env(),
            capture_output=True, text=True, timeout=60)

    def test_server_module_imports_cold(self):
        # ``import server`` executes server.py's module-level imports
        # (chat_api -> chat_engine -> ...), the exact chain that failed
        # cold when a bootstrap resolved to the wrong directory.
        result = self._run_cold("import server")
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import server' failed:\n"
                + result.stderr)

    def test_chat_engine_context_imports_cold(self):
        # The module whose sys.path bootstrap was off by one directory:
        # it must make the repo root importable on its own, without any
        # earlier import having done so.
        result = self._run_cold("import chat_engine.context")
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import chat_engine.context' failed:\n"
                + result.stderr)

    def test_loop_context_imports_cold(self):
        # The loop-side twin of the chat context module; same cold
        # requirement, same class of bootstrap.
        result = self._run_cold("import loop.context")
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import loop.context' failed:\n"
                + result.stderr)


if __name__ == "__main__":
    unittest.main()
