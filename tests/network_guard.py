"""Network guard for the ``tests/`` suite (loop-program tests).

The single implementation of the blocking function lives in
``shared/network_guard.py`` (loopback-exempt, importable from every
suite without dragging in ``ralph``). This module re-exports
``setUpModule``/``tearDownModule`` so the existing ``tests/`` modules
keep working unchanged, and keeps the ``ralph``-dependent self-test
(``NetworkGuardTests``) here.
"""

import unittest

import ralph
from shared.network_guard import setUpModule, tearDownModule  # noqa: F401


__all__ = ["setUpModule", "tearDownModule", "NetworkGuardTests"]


class NetworkGuardTests(unittest.TestCase):
    def test_unpatched_chat_fails_fast(self):
        with self.assertRaises(AssertionError):
            ralph.chat(
                "http://example",
                "",
                "fake",
                [{"role": "user", "content": "x"}],
            )
