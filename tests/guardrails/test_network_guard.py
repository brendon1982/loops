"""Self-test for the shared fail-fast network guard.

Verifies the guard installed by ``tests/guardrails/network_guard.py`` (a re-export
of ``shared/network_guard.py``): non-loopback connections are blocked
with an ``AssertionError``, loopback connections pass through, and
``tearDownModule`` restores the real ``socket.create_connection``.
"""

import socket
import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python tests/guardrails/test_network_guard.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared import network_guard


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
