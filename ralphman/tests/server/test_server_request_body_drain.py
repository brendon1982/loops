#!/usr/bin/env python3
"""Deterministic tests for the handler's unread-request-body drain.

The drain (``RalphManHandler._drain_unread_request_body``, run after
every request by ``handle_one_request``) fixes the WinError 10053 flake
in the chat-endpoints harness: routes that answer without reading the
request body (the stop routes) left the client's payload unread, and
Windows RST the connection on close, aborting the client's next
request. These tests exercise the drain path directly instead of
"running until it flakes".

They drive a bare ``RalphManHandler`` subclass over in-memory byte
streams — no socket, no ``paths`` configuration, no store, and no
production service is reachable (the 204 route never calls one).
"""

import io
import json
import os
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from server_support.server_handler import RalphManHandler  # noqa: E402

#: Logger channel the drain diagnostics are emitted on.
DRAIN_LOGGER = "ralphman.server.request"

#: Payload sent by the fake client; the route under test ignores it.
BODY = {"note": "decorative payload the route ignores"}
BODY_BYTES = json.dumps(BODY).encode("utf-8")

#: One well-formed POST request: the headers the handler parses plus
#: the body the route under test deliberately does not read.
REQUEST_BYTES = (
    b"POST /api/chats/abc/stop HTTP/1.1\r\n"
    b"Host: 127.0.0.1\r\n"
    b"Content-Type: application/json\r\n"
    b"Content-Length: %d\r\n"
    b"Connection: close\r\n"
    b"\r\n" % len(BODY_BYTES)
) + BODY_BYTES


class _FakeServer:
    """Minimal stand-in for the ThreadingHTTPServer the handler needs.

    ``handle_one_request`` stashes the in-flight request description on
    ``self.server._current_request``; a plain object with the attribute
    keeps the handler testable without binding a real server socket.
    """

    _current_request = None


class _FailingBodyStream:
    """Read stream that reports a pending body, then fails every read.

    Reproduces the client-gone-mid-drain case: the Content-Length says
    bytes are pending, but the first read errors (the peer died after
    sending the headers), so the drain's best-effort branch runs.
    """

    def __init__(self, length):
        self._remaining = length

    def read(self, size=-1):
        if self._remaining <= 0:
            return b""
        raise OSError("peer gone before the body arrived")


class _Headers:
    """Minimal header mapping for the drain unit tests."""

    def __init__(self, content_length):
        self._value = content_length

    def get(self, name, default=None):
        if name.lower() == "content-length" and self._value is not None:
            return str(self._value)
        return default


class _DrainTestHandler(RalphManHandler):
    """Handler whose POST route answers 204 without reading the body.

    The 204 response (no body, per HTTP) keeps the client from trying
    to read a response body, so the test observes exactly the drain
    behaviour: the request payload is consumed server-side and the
    connection closes cleanly after the response.
    """

    def do_POST(self):
        # Deliberately does NOT read the request body - the same shape
        # as the production stop routes.
        self.send_response(204)
        self.end_headers()


def _make_handler(rfile=b"", wfile=None, content_length=None):
    """Build a drain-test handler over the given in-memory streams."""
    if isinstance(rfile, bytes):
        rfile = io.BytesIO(rfile)
    if wfile is None:
        wfile = io.BytesIO()
    handler = _DrainTestHandler.__new__(_DrainTestHandler)
    handler.rfile = rfile
    handler.wfile = wfile
    handler.requestline = "POST /api/chats/abc/stop HTTP/1.1"
    handler.request_version = "HTTP/1.1"
    handler.close_connection = True
    handler.command = "POST"
    handler.path = "/api/chats/abc/stop"
    handler.protocol_version = "HTTP/1.1"
    if content_length is not None:
        handler.headers = _Headers(content_length)
    handler.server = _FakeServer()
    handler.address_string = lambda: "127.0.0.1"
    handler.log_request = lambda *args: None
    handler.log_error = lambda *args: None
    handler.log_message = lambda *args: None
    return handler


class RequestBodyDrainTest(unittest.TestCase):
    """Exercise the per-request drain deterministically."""

    def test_unread_body_is_drained_and_diagnostic_logged(self):
        """The route's ignored payload is consumed; the drain logs it."""
        wfile = io.BytesIO()
        handler = _make_handler(REQUEST_BYTES, wfile=wfile)
        with self.assertLogs(DRAIN_LOGGER, level="DEBUG") as captured:
            handler.handle_one_request()
        # The drain diagnostic fired: the route ignored a real payload.
        joined = "\n".join(captured.output)
        self.assertIn("route did not read the %d-byte request body"
                      % len(BODY_BYTES), joined)
        # The route answered 204 despite ignoring the body.
        self.assertIn(b"204 No Content", wfile.getvalue())
        # The handler's input buffer was consumed to the end: a
        # leftover byte would corrupt a keep-alive next request.
        self.assertEqual(handler.rfile.read(), b"")

    def test_drained_body_is_never_seen_by_the_next_request(self):
        """Keep-alive safety: a second request line parses cleanly.

        Without the drain the second ``parse_request`` would read the
        first request's JSON body as its request line and fail; with
        the drain the handler processes the second request normally.
        """
        wfile = io.BytesIO()
        handler = _make_handler(REQUEST_BYTES + REQUEST_BYTES, wfile=wfile)
        # Both requests carry ``Connection: close``, so the stdlib
        # would stop after the first; flip the flag the handler sets
        # from the parsed request so the keep-alive loop runs twice -
        # exactly the sequence the drain exists to protect.
        handler.handle_one_request()
        handler.close_connection = False  # stand in for keep-alive
        handler.handle_one_request()
        self.assertEqual(wfile.getvalue().count(b"204 No Content"), 2)
        # The second request's own body was consumed too.
        self.assertEqual(handler.rfile.read(), b"")

    def test_drain_failure_is_logged_debug_not_raised(self):
        """A dead client mid-drain is a best-effort debug log, not an error.

        The route already answered; a failed drain must not change the
        response or raise - the connection dies on close either way.
        The failing stream stands in for the socket whose peer died
        after sending the headers.
        """
        handler = _make_handler(content_length=len(BODY_BYTES))
        handler.rfile = _FailingBodyStream(len(BODY_BYTES))
        with self.assertLogs(DRAIN_LOGGER, level="DEBUG") as captured:
            handler._drain_unread_request_body()  # must not raise
        joined = "\n".join(captured.output)
        self.assertIn("request body drain failed", joined)

    def test_no_body_no_log(self):
        """A request without a body triggers no drain work or log."""
        handler = _make_handler(content_length=0)
        handler.rfile = _FailingBodyStream(0)
        with self.assertNoLogs(DRAIN_LOGGER, level="DEBUG"):
            handler._drain_unread_request_body()


if __name__ == "__main__":
    unittest.main()
