#!/usr/bin/env python3
"""Regression tests for malformed/non-HTTP connections on the server.

A raw TCP probe (garbage bytes instead of a request line, or connect
and immediate close) used to crash the per-request frame: the
post-request drain read ``self.headers``, which ``parse_request``
never assigns when the request line fails to parse
(`AttributeError: 'RalphManHandler' object has no attribute
'headers'`), and the traceback escaped to the error log.

The handler now skips the drain on that path and logs a warning with
the peer address; the connection closes on the stdlib's deferred
close path and the serving thread survives. These tests drive a real
server on an ephemeral loopback port with raw sockets. Each probe
reads until EOF first, so the server-side close (and its warning)
completes before the probe returns; Windows may still abort the
already-closed connection (WinError 10053) on that close, which is a
client-side artifact of the probe, not the handler's behavior.

Run with:  python -m unittest ralphman.tests.server.test_server_malformed_connection -v
"""

import logging
import os
import socket
import sys
import threading
import time
import unittest
import urllib.request
from unittest import mock

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import (  # noqa: F401
    TEST_POLL_INTERVAL,
    server,
)

#: Logger channel the malformed-connection warning lands on.
REQUEST_LOGGER = "ralphman.server.request"


class MalformedConnectionTest(unittest.TestCase):
    """A raw TCP probe is a warning log, not a traceback."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = server.RalphManServer(("127.0.0.1", 0),
                                          server.RalphManHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def _probe(self, payload):
        """Open a raw socket, send ``payload``, read to EOF, then close.

        Reading to EOF keeps the server side of the close (and its
        warning record) synchronous with the probe. The server may
        still RST on close (WinError 10053) when writing its 400 to a
        socket the probe already abandoned; that error surfaces in
        the server thread and never reaches the probe.
        """
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            if payload:
                sock.sendall(payload)
            while sock.recv(4096):
                pass

    def _wait_for_warning(self, collected, predicate, timeout=5.0):
        """Poll ``collected`` until a record satisfies ``predicate``.

        The malformed-connection warning is emitted on the server's
        per-connection thread, which may still be mid-close when the
        probe socket finishes; the record is not yet guaranteed.
        Returns the matching record.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for record in collected:
                if predicate(record):
                    return record
            time.sleep(0.02)
        self.fail("no matching warning record within %.1fs (saw: %r)"
                  % (timeout, [r.getMessage() for r in collected]))

    def _probing(self):
        """Context: collect WARNING+ records and forbid ERROR records.

        A recording handler is attached to the logger directly: the
        warning is emitted on another thread, so it must be observable
        while the probe block runs (``assertLogs`` only populates its
        watcher at context exit).
        """
        collected = []

        class _Collector(logging.Handler):
            def emit(self, record):
                collected.append(record)

        handler = _Collector(level=logging.WARNING)
        logger = logging.getLogger(REQUEST_LOGGER)
        logger.addHandler(handler)
        patcher = mock.patch.object(logger, "error")
        error_mock = patcher.start()

        def stop():
            patcher.stop()
            logger.removeHandler(handler)

        self.addCleanup(stop)
        return collected, error_mock

    def test_garbage_request_line_logs_warning_not_error(self):
        collected, error_mock = self._probing()
        self._probe(b"NOT-HTTP GARBAGE\r\n\r\n")
        record = self._wait_for_warning(collected, lambda r:
            "malformed connection from ('127.0.0.1'" in r.getMessage())
        self.assertEqual(error_mock.call_count, 0)
        self.assertEqual(record.levelno, logging.WARNING)
        # No traceback on the record: warning + context, not exc_info.
        self.assertIsNone(record.exc_info)

    def test_immediate_close_logs_warning_not_error(self):
        # Connect and close without sending anything: the handler
        # reads an empty request line and must not crash either.
        collected, error_mock = self._probing()
        # Connect and close without waiting: the empty-request-line
        # path sends no response, so the probe must not read first
        # (it would block until the socket timeout).
        with socket.create_connection(("127.0.0.1", self.port), timeout=5):
            pass
        self._wait_for_warning(collected, lambda r:
            "malformed connection from ('127.0.0.1'" in r.getMessage())
        self.assertEqual(error_mock.call_count, 0)

    def test_server_still_serves_valid_requests_after_probe(self):
        # The probe connections must not kill the serving thread:
        # a subsequent valid request on the same server answers.
        self._probe(b"NOT-HTTP GARBAGE\r\n\r\n")
        with socket.create_connection(("127.0.0.1", self.port), timeout=5):
            pass
        base = "http://127.0.0.1:%d" % self.port
        with urllib.request.urlopen(base + "/api/health", timeout=5) as resp:
            self.assertEqual(resp.status, 200)


if __name__ == "__main__":
    unittest.main()
