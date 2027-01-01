"""Self-test for the shared fail-fast network guard.

Verifies the guard installed by ``tests/guardrails/network_guard.py`` (a re-export
of ``shared/network_guard.py``): non-loopback connections are blocked
with an ``AssertionError``, loopback connections pass through, and
``tearDownModule`` restores the real ``socket.create_connection``.
"""

import os
import socket
import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python tests/guardrails/test_network_guard.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.shared import network_guard


class NetworkGuardTests(unittest.TestCase):
    """The guard blocks egress but exempts loopback."""

    def setUp(self):
        self._real = socket.create_connection
        network_guard.setUpModule()

    def tearDown(self):
        network_guard.tearDownModule()
        socket.create_connection = self._real

    def test_patched_guard_is_installed(self):
        self.assertIsNot(socket.create_connection,
                         self._real)

    def test_non_loopback_connection_is_blocked(self):
        for host in ("example.com", "api.example.com", "10.0.0.1",
                     "192.168.1.1"):
            with self.assertRaises(AssertionError, msg=host):
                socket.create_connection((host, 443), timeout=1)

    def test_protected_engine_port_loopback_is_blocked(self):
        """Loopback alone is not enough: a connection to the protected
        inference-engine port raises even on 127.0.0.1."""
        with self.assertRaises(AssertionError):
            socket.create_connection(("127.0.0.1", 8080), timeout=1)

    def test_protected_ports_env_var_overrides_the_default(self):
        os.environ["RALPH_TEST_PROTECTED_PORTS"] = "9999"
        try:
            with self.assertRaises(AssertionError):
                socket.create_connection(("127.0.0.1", 9999), timeout=1)
            # The default port is no longer protected: a loopback
            # connection on an explicitly chosen ephemeral port (not
            # 0 -- binding to 0 could in principle land on the default
            # protected port) still passes through.
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind(("127.0.0.1", 45678))
            server.listen(1)
            try:
                conn = socket.create_connection(
                    ("127.0.0.1", 45678), timeout=5)
                conn.close()
            finally:
                server.close()
        finally:
            del os.environ["RALPH_TEST_PROTECTED_PORTS"]

    def test_loopback_connection_is_allowed_through(self):
        """Loopback reaches the real create_connection: a live
        loopback listener accepts the connection, proving the guard
        did not block it (a blocked host raises AssertionError
        instead)."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        try:
            conn = socket.create_connection(
                ("127.0.0.1", server.getsockname()[1]), timeout=5)
            conn.close()
        except AssertionError:
            self.fail("loopback connection was blocked by the guard")
        finally:
            server.close()

    def test_tear_down_restores_the_real_function(self):
        network_guard.tearDownModule()
        self.assertIs(socket.create_connection, self._real)


if __name__ == "__main__":
    unittest.main()
