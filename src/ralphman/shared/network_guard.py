"""Shared fail-fast network guard for the test suites.

A missed mock previously sent a test to the configured API (or to
http://example) and hung until the harness timeout, or silently hit the
real network. Each test module that can reach the network installs this
guard via::

    from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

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
Loopback is exempt for in-process test servers, **except the protected
inference-engine port** (default 8080, the port of the production
default baseUrl; ``RALPH_TEST_PROTECTED_PORTS`` overrides it): a test
reaching the engine on loopback is a missed mock, so it raises too.
Non-loopback addresses (anything other than ``127.0.0.0/8``, ``::1``,
or ``localhost``) are always blocked.

``tests/guardrails/network_guard.py`` re-exports ``setUpModule``/``tearDownModule``
from here; ``tests/guardrails/test_network_guard.py`` self-tests the guard.
"""

import os
import socket

_REAL_CREATE_CONNECTION = socket.create_connection

#: Port of the production default inference baseUrl
#: (``ralphman/settings/defaults.py``). Overridable via the
#: ``RALPH_TEST_PROTECTED_PORTS`` env var (comma-separated).
_DEFAULT_PROTECTED_PORT = 8080

#: Loopback address prefixes that the guard allows through.
_LOOPBACK_PREFIXES = ("127.", "::1", "localhost")


def _is_loopback(host):
    """Return True if ``host`` is a loopback address the guard allows."""
    if not isinstance(host, str):
        # Non-string hosts (bytes, integers, None) are not loopback.
        return False
    lowered = host.lower()
    return any(lowered.startswith(prefix) for prefix in _LOOPBACK_PREFIXES)


def _is_protected_port(port):
    """Return True if ``port`` is a protected inference-engine port.

    The default comes from the production default baseUrl port; the
    ``RALPH_TEST_PROTECTED_PORTS`` env var (comma-separated) overrides
    it. The settings store is deliberately NOT consulted: tests sandbox
    ``paths`` to temp dirs and must not read the live data dir.
    """
    if port is None:
        return False
    raw = os.environ.get("RALPH_TEST_PROTECTED_PORTS")
    if raw:
        try:
            ports = {int(part.strip()) for part in raw.split(",")
                     if part.strip()}
        except ValueError:
            return False
    else:
        ports = {_DEFAULT_PROTECTED_PORT}
    return port in ports


def _guarded_create_connection(address, *args, **kwargs):
    """Block non-loopback connections and the engine port; allow the
    rest of loopback through."""
    host = address[0] if isinstance(address, tuple) and address else address
    port = address[1] if isinstance(address, tuple) and len(address) > 1 else None
    if _is_loopback(host):
        if _is_protected_port(port):
            raise AssertionError(
                "test attempted a connection to the configured inference "
                "engine at %r (protected port); patch the transport "
                "(e.g. urllib.request.urlopen or shared.api_client) "
                "instead of hitting the real engine" % (address,)
            )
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
