"""Shared fail-fast network guard for the test suites.

A missed mock previously sent a test to the configured API (or to
http://example) and hung until the harness timeout, or silently hit the
real network. Each test module that can reach the network installs this
guard via::

    from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

``setUpModule`` replaces ``socket.create_connection`` with a function
that raises ``AssertionError`` immediately; ``tearDownModule`` restores
the real function. The parallel test runner isolates modules into
separate processes, so the guard must be installed per module -- but
there is exactly one implementation of the blocking function, here.

Loopback exemption
------------------

Several test modules (the HTTP-server tests in ``ralphman/tests/``)
serve their own ``ThreadingHTTPServer`` bound to ``127.0.0.1`` and make
loopback requests to it. ``socket.create_connection`` is used for
loopback connections too, so a blanket block would break those tests.
The guard therefore only blocks connections to **non-loopback**
addresses (anything other than ``127.0.0.0/8``, ``::1``, or
``localhost``). The goal is to block egress to the configured API, not
to break the in-process test servers.

``tests/network_guard.py`` re-exports ``setUpModule``/``tearDownModule``
from here and keeps the ``ralph``-dependent self-test
(``NetworkGuardTests``) in the ``tests/`` suite.
"""

import socket

_REAL_CREATE_CONNECTION = socket.create_connection

#: Loopback address prefixes that the guard allows through.
_LOOPBACK_PREFIXES = ("127.", "::1", "localhost")


def _is_loopback(host):
    """Return True if ``host`` is a loopback address the guard allows."""
    if not isinstance(host, str):
        # Non-string hosts (bytes, integers, None) are not loopback.
        return False
    lowered = host.lower()
    return any(lowered.startswith(prefix) for prefix in _LOOPBACK_PREFIXES)


def _guarded_create_connection(address, *args, **kwargs):
    """Block non-loopback connections; allow loopback through."""
    host = address[0] if isinstance(address, tuple) and address else address
    if _is_loopback(host):
        return _REAL_CREATE_CONNECTION(address, *args, **kwargs)
    raise AssertionError(
        "test attempted a real network connection to %r; "
        "patch the transport (e.g. urllib.request.urlopen or "
        "shared.api_client) instead of hitting the network" % (host,)
    )


def setUpModule():
    socket.create_connection = _guarded_create_connection


def tearDownModule():
    socket.create_connection = _REAL_CREATE_CONNECTION


__all__ = ["setUpModule", "tearDownModule"]
