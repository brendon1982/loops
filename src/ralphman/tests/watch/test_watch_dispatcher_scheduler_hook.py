"""Scheduler-hook path tests for the watch dispatcher.

Extracted from ``test_watch_dispatcher.py`` for cohesion: these tests
drive a real ``Scheduler`` end to end (card -> done -> fired
subscription), a scenario distinct from the dispatcher's event-matching
core. Shares the same fixture mixin.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_scheduler_hook -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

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


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402
from ralphman.watch_dispatcher import WatchDispatcher  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


class WatchDispatcherSchedulerHookTest(WatchDispatcherFixtureMixin, unittest.TestCase):

    # -- the scheduler hook path ------------------------------------------------

    def test_scheduler_done_move_fires_subscription_via_hook_path(self):
        # End to end: a real scheduler drives a card to done; its
        # lifecycle publish (board card_moved + goal.transition) fires
        # the pending subscription through the hook path — no sweep.
        from ralphman.scheduler import Scheduler
        from scheduler_helpers import FakeResult, FakeRunner

        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")

        scheduler = Scheduler(self.store, FakeRunner([FakeResult("complete")]),
                              poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "done"))
        finally:
            scheduler.stop()

        self.assertGreaterEqual(self.consume(), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))


if __name__ == "__main__":
    unittest.main()
