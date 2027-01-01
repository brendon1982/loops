#!/usr/bin/env python3
"""Clock-seam test for the watch dispatcher's wait-drain poll loop.

``DeliveryMixin._spawn_wait_drain`` waits for the completing worker to
exit before draining the queue: a deadline loop that takes its time
from the dispatcher's injected ``clock`` (default ``RealClock``). This
test drives the loop with a :class:`FakeClock` whose ``sleep`` advances
virtual time, so the 5-second deadline is consumed instantly and the
recorded 0.01-second sleep slices prove the loop ran.

Run with:  python -m unittest tests.test_watch_dispatcher_clock -v
"""

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared.testing import FakeClock  # noqa: E402
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402


def capture_thread_target(spawn):
    """Run ``spawn()`` with ``Thread.start`` neutered; run the target inline.

    ``_spawn_wait_drain`` builds the wait-and-drain daemon thread and
    starts it. ``Thread.start`` raises when the interpreter is already
    shutting down (the dispatcher's own threads may outlive the test),
    so neutering ``start`` both captures the drain thread
    deterministically and makes the test robust against that shutdown
    race. The captured target is executed on this thread.
    """
    captured = []

    def fake_start(self):
        captured.append(self)

    original_start = threading.Thread.start
    threading.Thread.start = fake_start
    try:
        spawn()
    finally:
        threading.Thread.start = original_start
    assert len(captured) == 1, "expected exactly one drain thread"
    thread = captured[0]
    thread._target(*thread._args, **thread._kwargs)




class WatchDispatcherClockTest(WatchDispatcherFixtureMixin, unittest.TestCase):
    def test_wait_drain_poll_loop_uses_injected_clock(self):
        dispatcher = self.dispatcher
        clock = FakeClock()
        plain_sleep = clock.sleep

        def advancing_sleep(seconds):
            plain_sleep(seconds)
            clock.advance(seconds)  # virtual time burns the deadline

        dispatcher.clock = clock
        dispatcher.clock.sleep = advancing_sleep
        dispatcher._worker_alive = lambda chat_id: True  # never exits
        drained = []
        dispatcher._drain = lambda chat_id: drained.append(chat_id)
        dispatcher._drain_wait.add("c1")

        capture_thread_target(
            lambda: dispatcher._spawn_wait_drain("c1"))

        self.assertEqual(drained, ["c1"])
        self.assertNotIn("c1", dispatcher._drain_wait)
        # The loop slept 0.01-second slices until the 5s virtual
        # deadline elapsed (~500 slices); it never touched the wall
        # clock and never really slept.
        self.assertTrue(clock.sleeps)
        self.assertTrue(all(s == 0.01 for s in clock.sleeps))
        self.assertGreaterEqual(len(clock.sleeps), 400)


if __name__ == "__main__":
    unittest.main()
