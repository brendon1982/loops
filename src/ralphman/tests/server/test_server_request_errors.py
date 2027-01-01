#!/usr/bin/env python3
"""Tests for unhandled request-error logging in the HTTP server.

The stdlib ``socketserver.BaseServer.handle_error`` only ``print()``s
a traceback to stderr, so an exception escaping a route handler left
no record in ``server.log``. ``RalphManServer.handle_error`` turns
the same event into a log record (with full traceback and the
in-flight request line); these tests verify the record is emitted
and names the failing request.

Run with:  python -m unittest ralphman.tests.server.test_server_request_errors -v
"""

import logging
import sqlite3
import threading
import unittest
import urllib.request
from unittest import mock

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import (  # noqa: F401
    TEST_POLL_INTERVAL,
    chat_api_routes,
    server,
)


class RequestErrorLoggingTest(unittest.TestCase):
    """handle_error must log, not just print, and name the request."""

    def test_handle_error_logs_exception_with_request_line(self):
        httpd = server.RalphManServer(("127.0.0.1", 0),
                                      server.RalphManHandler)
        httpd._current_request = "GET /api/chats"
        with mock.patch.object(
                logging.getLogger("ralphman.server.request"),
                "error") as error_mock:
            httpd.handle_error(object(), ("127.0.0.1", 54321))
        httpd.server_close()
        self.assertEqual(error_mock.call_count, 1)
        args = error_mock.call_args[0]
        self.assertIn("GET /api/chats", args[1])
        self.assertEqual(args[2], ("127.0.0.1", 54321))
        # The traceback travels with the record (exc_info=True).
        self.assertTrue(error_mock.call_args[1].get("exc_info"))

    def test_unknown_request_still_logged(self):
        # No request in flight: the record still lands, with a
        # placeholder instead of crashing the error path.
        httpd = server.RalphManServer(("127.0.0.1", 0),
                                      server.RalphManHandler)
        httpd._current_request = None
        with mock.patch.object(
                logging.getLogger("ralphman.server.request"),
                "error") as error_mock:
            httpd.handle_error(object(), ("127.0.0.1", 1))
        httpd.server_close()
        self.assertEqual(error_mock.call_count, 1)
        self.assertIn("(unknown request)", error_mock.call_args[0][1])

    def test_live_server_logs_route_exception_end_to_end(self):
        """An exception escaping a route handler produces a log record.

        A route is patched to raise; the request goes through the
        real server; the error logger must receive the record with
        the request line and the traceback.
        """
        httpd = server.RalphManServer(("127.0.0.1", 0),
                                      server.RalphManHandler)
        thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        thread.start()
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
        try:
            def boom(*args, **kwargs):
                raise sqlite3.OperationalError(
                    "no such table: queued_messages")

            # Patch the route module itself (the handler resolves it
            # through ``server_handler``); the patch lands on the
            # shared module object either way.
            with mock.patch.object(chat_api_routes,
                                   "handle_chats_get", side_effect=boom):
                with mock.patch.object(
                        logging.getLogger("ralphman.server.request"),
                        "error") as error_mock:
                    try:
                        urllib.request.urlopen(base + "/api/chats",
                                               timeout=5)
                    except Exception:
                        pass  # the connection drops; the log is the assert
            self.assertEqual(error_mock.call_count, 1)
            args = error_mock.call_args[0]
            self.assertIn("GET /api/chats", args[1])
            self.assertTrue(error_mock.call_args[1].get("exc_info"))
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
