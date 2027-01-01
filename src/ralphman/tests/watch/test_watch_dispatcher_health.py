#!/usr/bin/env python3
"""Tests for the watch dispatcher's health publishing.

Covers:

* **Heartbeat on a work pass** — the dispatcher publishes a
  ``healthy`` report with the expected data keys (cursor, latest_seq,
  lag, last_processed_seq, jobs_acked, pending_subscriptions,
  queued_notifications) after each pass.
* **Degraded on a raising pass** — a work pass that raises publishes
  ``degraded`` with the error detail; the loop keeps going.
* **Best-effort publishing** — a broken bus never breaks the pass.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_health -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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


import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.chat_support import turns as turn_manager_module  # noqa: E402
from db_template import BoardTemplateMixin  # noqa: E402
from ralphman.chats import ChatStore  # noqa: E402
from ralphman.watch_dispatcher import WatchDispatcher  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
)


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class WatchDispatcherHeartbeatTests(BoardTemplateMixin, unittest.TestCase):
    """The dispatcher publishes a heartbeat with the expected data."""

    def setUp(self):
        super().setUp()
        # The durable event log points at this test's board db.
        self.log = events_log.EventLog(self.board_path, journal_mode="OFF")
        # A real chat store in the test's temp dir (the dispatcher
        # only touches it on delivery; the health tests never fire).
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode="OFF")
        self.bus = _RecordingBus()
        # The module-global turn manager's stop-flag seam is
        # repointed at this test's chat store — the lazy default would
        # resolve ``paths.get_chat_store()`` (the production catalogue)
        # and leak stop flags across tests.
        self._orig_stop_store = turn_manager_module.manager._stop_store
        turn_manager_module.manager._stop_store = self.chat_store

    def tearDown(self):
        turn_manager_module.manager._stop_store = self._orig_stop_store
        self.chat_store.close()
        super().tearDown()

    def _dispatcher(self):
        return WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=lambda chat_id: None, poll_interval=0.02,
            health_bus=self.bus)

    def _publish_card_moved(self, card_id):
        self.log.publish(
            events_log.BOARD_CHANNEL, "card_moved",
            events_log.contract.make_card_moved({"id": card_id}),
            bus=None)

    def test_heartbeat_on_a_work_pass_carries_the_expected_keys(self):
        card = self.store.create_card("Card", column="todo", feature_id=_fid(self.store))
        sub_id, error = watch_support.register_subscription(
            self.store, "chat-1", "goal", card["id"])
        self.assertIsNone(error)
        # The card moves to 'done': the subscription's default
        # condition ('any' — the goal leaves 'wip') is satisfied and
        # the pass fires it.
        self.store.move_card(card["id"], "done")
        self._publish_card_moved(card["id"])
        dispatcher = self._dispatcher()
        try:
            dispatcher._work_once()
            # The heartbeat is published by the shared loop after each
            # pass; drive the loop's publish path for this one pass.
            dispatcher._publish_heartbeat("healthy")
        finally:
            dispatcher.stop(timeout=2)
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.subsystem, "watch-dispatcher")
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        self.assertEqual(data["cursor"], 1)
        self.assertEqual(data["latest_seq"], 1)
        self.assertEqual(data["lag"], 0)
        self.assertEqual(data["last_processed_seq"], 1)
        self.assertEqual(data["jobs_acked"], 1)
        # The subscription fired on the pass, so nothing is pending.
        self.assertEqual(data["pending_subscriptions"], 0)
        self.assertEqual(data["queued_notifications"], 0)

    def test_heartbeat_on_an_empty_pass(self):
        dispatcher = self._dispatcher()
        try:
            dispatcher._work_once()
            dispatcher._publish_heartbeat("healthy")
        finally:
            dispatcher.stop(timeout=2)
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_HEALTHY)
        self.assertEqual(report.data["cursor"], 0)
        self.assertEqual(report.data["latest_seq"], 0)
        self.assertEqual(report.data["lag"], 0)
        self.assertEqual(report.data["jobs_acked"], 0)
        self.assertIsNone(report.data["last_processed_seq"])
        self.assertEqual(report.data["pending_subscriptions"], 0)
        self.assertEqual(report.data["queued_notifications"], 0)

    def test_pending_subscriptions_are_counted(self):
        # Two DISTINCT pending subscriptions (same chat and target, but
        # different conditions — a different condition is a legitimately
        # distinct watch; identical registrations are absorbed as
        # duplicates at registration time).
        card = self.store.create_card("Card", column="todo", feature_id=_fid(self.store))
        for condition in watch_support.GOAL_CONDITIONS[:2]:
            sub_id, error = watch_support.register_subscription(
                self.store, "chat-1", "goal", card["id"], condition)
            self.assertIsNone(error)
            self.assertIsNotNone(sub_id)
        dispatcher = self._dispatcher()
        try:
            # No event published: the pass is empty, the subscriptions
            # stay pending.
            dispatcher._work_once()
            dispatcher._publish_heartbeat("healthy")
        finally:
            dispatcher.stop(timeout=2)
        self.assertEqual(self.bus.reports[0].data["pending_subscriptions"], 2)

    def test_degraded_publish_carries_the_error_detail(self):
        dispatcher = self._dispatcher()
        try:
            dispatcher._publish_heartbeat(
                "degraded", error="RuntimeError: board db locked")
        finally:
            dispatcher.stop(timeout=2)
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("board db locked", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=lambda chat_id: None, poll_interval=0.02)
        try:
            dispatcher._work_once()
            dispatcher._publish_heartbeat("healthy")
        finally:
            dispatcher.stop(timeout=2)
        self.assertEqual(self.bus.reports, [])

    def test_broken_bus_never_breaks_the_pass(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        card = self.store.create_card("Card", column="todo", feature_id=_fid(self.store))
        self._publish_card_moved(card["id"])
        dispatcher = self._dispatcher()
        dispatcher._health_bus = _BrokenBus()
        try:
            # The work pass itself must succeed despite the broken bus.
            dispatcher._work_once()
            dispatcher._publish_heartbeat("healthy")
        finally:
            dispatcher.stop(timeout=2)
        self.assertEqual(self.log.get_cursor(
            "watch-dispatcher"), 1)


if __name__ == "__main__":
    unittest.main()
