#!/usr/bin/env python3
"""Shared test doubles for exercising the SSE endpoint without sockets.

``FakeWFile`` records everything written to the client stream;
``FakeHandler`` is a minimal stand-in for ``RalphManHandler`` whose
``_validate_sse_channel`` delegates to the real implementation, so SSE
channel-validation behavior stays exercised against production code.

Extracted from ``test_board_sse.py`` into a shared helper module because
both the board-SSE tests and the board live-update tests attach these
doubles to a real ``sse.serve_sse`` handler thread.

Callers must have ``server`` importable (the sys.path bootstrap used by
the test modules that import this helper).
"""

import io
import os
import sys

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)

import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811


class FakeWFile(io.BytesIO):
    """A wfile that records everything written to it."""

    def flush(self):
        pass


class FakeHandler:
    """Minimal stand-in for RalphManHandler for ``_serve_sse``."""

    def __init__(self, path, wfile=None):
        self.path = path
        self.wfile = wfile if wfile is not None else FakeWFile()
        self.close_connection = False
        self.error_status = None
        self.error_message = None

    def send_response(self, status):
        pass

    def send_header(self, name, value):
        pass

    def end_headers(self):
        pass

    def _send_error_json(self, message, status=400):
        self.error_status = status
        self.error_message = message

    def _validate_sse_channel(self, channel):
        return server.RalphManHandler._validate_sse_channel(self, channel)
