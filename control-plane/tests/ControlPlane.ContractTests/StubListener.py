#!/usr/bin/env python3
"""Test-only stand-in for the workspace server in the pid-parity test.

Unlike StubServer.cmd this stub actually LISTENS on the port it is
given, so the contract test can compare the pid the plane reports
against the OS listener (IPGlobalProperties) — the pid-parity proof
the launcher-stub bug broke.

The stub serves until the plane stops it (hard kill on Windows; the
test fixture's kill-the-process-tree teardown is the backstop). The
one self-exit condition is an already-closed standard input:
DetachedProcessSpawner never redirects stdin, so a stub spawned by a
host whose own stdin is dead (the dotnet testhost under ``dotnet
test``) would die on any stdin read — and a watchdog thread that
probed stdin eagerly would ``os._exit`` before the port was ever
bound. Instead the stdin check happens lazily, per connection: a
stdin handle that is OPEN keeps the stub serving (deterministic
plane-kill evidence), while a handle already at EOF (peek fails, and
reading confirms nothing is coming) ends the stub cleanly — a
closed stdin can never be reopened, so the exit is unambiguous.

The plane hands the stub the derived argv (<interpreter> <script>
--root ... --data-dir ... --port N); the spawn seam replaces the
script with this file, so the flags reach this script unchanged —
only --port is read.
"""

from __future__ import annotations

import select
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server naming
        body = b"stub-listener\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # silent by design: the stub is test scaffolding


def _stdin_is_closed() -> bool:
    """True when standard input is a handle that is already done.

    A closed (or EOF-at) handle is unambiguous: it can never be
    reopened, so anything reading stdin will never see a byte. An
    open handle that merely has nothing buffered yet (peek returns
    empty without error, or blocks) keeps the stub serving — a
    negative peek answer on a live pipe is a race, not an exit
    signal.
    """
    if sys.stdin is None:
        return True
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError):
        return True
    if not hasattr(select, "select"):  # POSIX: peek before deciding
        return False
    try:
        readable, _, _ = select.select([fd], [], [], 0)
    except (OSError, ValueError):
        return True  # select rejects a closed handle
    if not readable:
        return False  # open handle, nothing buffered yet: keep serving
    try:
        sys.stdin.buffer.peek(1)
    except (OSError, ValueError):
        return True  # the handle is closed
    return False  # peeked a byte (or empty, non-error): serving on


def main() -> int:
    port = int(sys.argv[sys.argv.index("--port") + 1])
    server = HTTPServer(("127.0.0.1", port), _Handler)
    try:
        while True:
            server.handle_request()
            if _stdin_is_closed():
                return 0
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
