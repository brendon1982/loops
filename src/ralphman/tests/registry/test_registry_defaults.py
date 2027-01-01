#!/usr/bin/env python3
"""Tests for :mod:`ralphman.registry.defaults` port resolution.

Covers ``default_port``'s two-part scan (registry dedup AND a
best-effort OS availability probe) with a FAKE probe, the probe's
skip-not-error contract (a raising probe is treated as a skip), the
``ValueError`` when the range is exhausted, and — in one deliberate
integration test — the real loopback bind probe skipping a busy port.
No other test here performs a real network bind; the module installs
the shared fail-fast network guard (loopback binds are unaffected by
it — it blocks ``socket.create_connection``, not ``bind``).

Run with:  python -m unittest ralphman.tests.registry.test_registry_defaults -v
"""

from __future__ import annotations

import os
import socket
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.registry.defaults import (  # noqa: E402
    PORT_SCAN_BASE,
    PORT_SCAN_LIMIT,
    default_port,
    probe_port_free,
)


def _busy_probe(busy):
    """A fake probe: True when ``port`` is NOT in the ``busy`` set."""
    return lambda port: port not in busy


class DefaultPortProbeTestCase(unittest.TestCase):
    """default_port scans with an injected fake probe."""

    def test_scan_returns_first_port_passing_both_checks(self):
        # 8000/8001 fail the probe; 8002 passes -> resolved.
        probe = _busy_probe({8000, 8001})
        self.assertEqual(default_port([], probe=probe), 8002)

    def test_registry_claimed_ports_skip_without_consulting_probe(self):
        consulted = []

        def probe(port):
            consulted.append(port)
            return True

        # 8000 claimed in the registry (dict entry), 8001 as a plain
        # port: neither may reach the probe.
        result = default_port([{"port": 8000}, 8001], probe=probe)
        self.assertEqual(result, 8002)
        self.assertEqual(consulted, [8002])

    def test_exhausted_probe_range_raises_value_error(self):
        probe = _busy_probe(set(range(PORT_SCAN_BASE, PORT_SCAN_LIMIT + 1)))
        with self.assertRaises(ValueError):
            default_port([], probe=probe)

    def test_raising_probe_is_a_skip_not_fatal(self):
        def flaky_probe(port):
            if port == 8000:
                raise RuntimeError("probe contract broken")
            return True

        self.assertEqual(default_port([], probe=flaky_probe), 8001)

    def test_falsy_non_bool_probe_results_are_skipped(self):
        # The contract is bool; any falsy result is still "skip".
        def probe(port):
            return {8000: 0, 8001: None}.get(port, True)
        self.assertEqual(default_port([], probe=probe), 8002)


class RealProbeTestCase(unittest.TestCase):
    """One deliberate integration test against the real loopback bind."""

    def test_real_probe_skips_a_busy_port(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        busy_port = sock.getsockname()[1]
        self.assertFalse(probe_port_free(busy_port))
        # The busy port is skipped by the scan; the next registry-free
        # probe-passing port wins (the busy port is ephemeral, far above
        # the scan base, so 8000 is the answer).
        def probe(port):
            return port != busy_port
        self.assertEqual(default_port([], probe=probe), PORT_SCAN_BASE)

    def test_real_probe_swallows_bind_errors(self):
        # The probe must never raise: a denied bind (PermissionError /
        # WinError access-denied) and a plain OSError both report False.
        for error in (PermissionError("denied"), OSError("boom")):
            with self.subTest(error=type(error).__name__):
                self.assertFalse(
                    _probe_with_failing_bind(error))


def _probe_with_failing_bind(error):
    """Run the real probe with the socket bind forced to raise ``error``.

    The socket factory is patched so no real bind (and no real
    filesystem/network side effect) happens; everything else — the
    debug logging, the False verdict — is the probe's real code path.
    """
    import ralphman.registry.defaults as defaults

    class _FailingSocket(socket.socket):
        def bind(self, address):
            raise error

    original = socket.socket
    socket.socket = _FailingSocket
    try:
        return defaults.probe_port_free(PORT_SCAN_BASE)
    finally:
        socket.socket = original


if __name__ == "__main__":
    unittest.main()
