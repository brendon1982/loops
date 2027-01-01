#!/usr/bin/env python3
"""Tests for the SSE endpoint (server.py ``_serve_sse``).

The handler is exercised directly with a fake handler object (no socket):
``_serve_sse`` only touches ``self.path``, ``self.wfile``,
``self.close_connection`` and the JSON error helpers, so a stub with those
attributes is enough.

Run with:  python -m unittest tests.test_sse -v
"""

import io
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.events as event_bus_module  # noqa: E402
events = event_bus_module  # noqa: F811  # noqa: E402
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811
import ralphman.sse  # noqa: E402
sse = ralphman.sse  # noqa: F811
from ralphman.chats import ChatStore  # noqa: E402

class FakeWFile(io.BytesIO):
    """A wfile that can be made to fail on write (client gone)."""

    def __init__(self, fail_after=None):
        super().__init__()
        self.fail_after = fail_after
        self.writes = 0

    def write(self, data):
        self.writes += 1
        if self.fail_after is not None and self.writes > self.fail_after:
            raise BrokenPipeError("client is gone")
        return super().write(data)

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


class SSEHandlerTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("SSE")
        self._saved_store = paths.chat_store
        paths.chat_store = self.store
        self._saved_heartbeat = sse.SSE_HEARTBEAT_SECONDS
        # The shutdown flag is process-global and other modules' tests
        # may leave it set; always start from a fresh cleared Event so
        # handler loops actually stream.
        self._saved_shutdown = sse.sse_shutdown
        sse.sse_shutdown = threading.Event()

    def tearDown(self):
        sse.sse_shutdown.set()  # unblock any handler still looping
        # Close our store BEFORE restoring the snapshot: the flush
        # guard reports stores whose close() was never called, and
        # restoring first would leave this one permanently unclosed.
        self.store.close()
        paths.chat_store = self._saved_store
        sse.sse_shutdown = self._saved_shutdown  # restore, do not mutate
        sse.SSE_HEARTBEAT_SECONDS = self._saved_heartbeat
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_handler(self, handler):
        thread = threading.Thread(target=server.RalphManHandler._serve_sse,
                                  args=(handler,), daemon=True)
        thread.start()
        return thread

    def _wait_subscribed(self, chat_id):
        """Block until the handler thread has subscribed to ``chat_id``."""
        import time
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if event_bus_module.bus.subscriber_count(chat_id) >= 1:
                return True
            time.sleep(0.01)
        return False

    # -- validation --------------------------------------------------------

    def test_missing_chat_id_is_400(self):
        handler = FakeHandler("/api/events")
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 400)

    def test_unknown_chat_is_404(self):
        handler = FakeHandler("/api/events?chatId=nope")
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 404)

    # -- streaming ----------------------------------------------------------

    def test_streams_events_and_heartbeats(self):
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?chatId=%s" % self.chat["id"], wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed(self.chat["id"]))
            event_bus_module.bus.publish(self.chat["id"], "message",
                                         {"seq": 1, "text": "hi"})
            # Wait for the event frame and at least one heartbeat.
            import time
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                data = wfile.getvalue()
                if b"event: message" in data and b": ping" in data:
                    break
                time.sleep(0.01)
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        data = wfile.getvalue()
        self.assertIn(b"event: message", data)
        self.assertIn(b'"seq": 1', data)
        self.assertIn(b": ping", data)
        # The subscriber must be cleaned up on exit.
        self.assertEqual(
            event_bus_module.bus.subscriber_count(self.chat["id"]), 0)

    def test_chat_connection_receives_no_board_events(self):
        # Board-view multiplexing must not bleed into chat connections:
        # a chatId=... stream carries only that chat's events, even while
        # board-channel publishes are happening.
        import time
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?chatId=%s" % self.chat["id"], wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed(self.chat["id"]))
            event_bus_module.bus.publish("board", "card_moved",
                                         {"card": {"id": "x"}})
            event_bus_module.bus.publish(self.chat["id"], "message",
                                         {"seq": 1, "text": "hi"})
            # Let several poll cycles pass so a stray board event would
            # have surfaced by now. This is a real-threads liveness
            # window (the SSE handler polls on its own thread), so a
            # virtual clock cannot replace it; the short real sleep stays.
            time.sleep(0.2)
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        data = wfile.getvalue()
        self.assertIn(b"event: message", data)
        self.assertNotIn(b"card_moved", data)
        self.assertNotIn(b'"channel": "board"', data)
        # The chat connection subscribed to exactly one channel.
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)
        self.assertEqual(
            event_bus_module.bus.subscriber_count(self.chat["id"]), 0)

    def test_exits_cleanly_on_write_failure(self):
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        wfile = FakeWFile(fail_after=1)  # first write (headers-free body) ok
        handler = FakeHandler("/api/events?chatId=%s" % self.chat["id"], wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed(self.chat["id"]))
            import time
            # Publish enough events that the handler must write again and
            # hit the BrokenPipeError.
            for i in range(5):
                event_bus_module.bus.publish(
                    self.chat["id"], "message", {"seq": i})
                time.sleep(0.01)
            thread.join(timeout=5)
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())  # exited, no exception leaked
        self.assertEqual(
            event_bus_module.bus.subscriber_count(self.chat["id"]), 0)

    def test_shutdown_flag_stops_the_loop(self):
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        handler = FakeHandler("/api/events?chatId=%s" % self.chat["id"])
        thread = self._run_handler(handler)
        self.assertTrue(self._wait_subscribed(self.chat["id"]))
        sse.sse_shutdown.set()
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(
            event_bus_module.bus.subscriber_count(self.chat["id"]), 0)


class PullEventClockSeamTest(unittest.TestCase):
    """``_pull_event`` takes an injected clock (default ``RealClock``).

    A :class:`FakeClock` makes the heartbeat deadline consume instantly:
    every poll slice is recorded instead of really sleeping.
    """

    def test_pull_event_deadline_slices_via_injected_clock(self):
        import queue
        from ralphman.shared.testing import FakeClock

        # The shutdown flag is process-global; other modules' tests may
        # leave it set, which would make the pull return immediately.
        saved_shutdown = sse.sse_shutdown
        sse.sse_shutdown = threading.Event()
        clock = FakeClock()
        plain_sleep = clock.sleep

        def advancing_sleep(seconds):
            plain_sleep(seconds)
            clock.advance(seconds)  # virtual time burns the deadline

        clock.sleep = advancing_sleep
        original_heartbeat = sse.SSE_HEARTBEAT_SECONDS
        try:
            sse.SSE_HEARTBEAT_SECONDS = 0.15
            result = sse._pull_event([(queue.Queue(), False)], clock=clock)
        finally:
            sse.SSE_HEARTBEAT_SECONDS = original_heartbeat
            sse.sse_shutdown = saved_shutdown

        # Empty queue: the deadline expires and the pull yields None ...
        self.assertIsNone(result)
        # ... via 0.05-second virtual sleep slices, no real waiting.
        self.assertTrue(clock.sleeps)
        # Every slice is the 0.05 poll cap or the final remainder.
        self.assertTrue(all(0 < s <= 0.05 for s in clock.sleeps))
        self.assertEqual(sum(clock.sleeps), 0.15)


if __name__ == "__main__":
    unittest.main()
