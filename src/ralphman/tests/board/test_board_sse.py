#!/usr/bin/env python3
"""Tests for the board-scoped SSE channels (server.py ``_serve_sse``).

Covers the ``?channel=board`` and ``?channel=card-<id>`` modes of
``GET /api/events``: validation, streaming of board publishes (card
lifecycle, scheduler status), and poll-and-publish of new goal-DB
event rows on ``card-<id>`` channels. The handler runs against a fake
handler object (no socket); ``server.configure()`` points every runtime
file at a temp dir.

Run with:  python -m unittest ralphman.tests.board.test_board_sse -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
import sys
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.board_api  # noqa: E402
board_api = ralphman.board_api  # noqa: F811
from ralphman import events as event_bus_module  # noqa: E402
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
import ralphman.scheduler_service as scheduler_service  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811
import ralphman.sse  # noqa: E402
sse = ralphman.sse  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
from tools.support.test_db import inspect_connect  # noqa: E402

# Every mutable ``paths`` attribute (see ``paths_snapshot.py``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from event_wait_helpers import (  # noqa: E402
    collect_events_until,
    subscribe_with_queue,
    wait_for_frames,
)
from sse_handler_helpers import FakeHandler, FakeWFile  # noqa: E402,F401

#: A syntactically valid but nonexistent card id (32 hex chars).
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"


class BoardSSEChannelTest(PathsTemplateMixin, unittest.TestCase):
    # This module configures without the journal-mode seam today (the
    # production WAL default); keep it that way.
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        # Configure over a copy of the harness's pre-migrated board template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # Point the durable event log at this test's board db so
        # publishes write into the throwaway database, not the real
        # data/board.db (WAL default kept: ``template_journal_mode=None``).
        events_log.set_default_log(events_log.EventLog(paths.BOARD_DB_FILE))
        # ``events.publish`` fans out to the top-level module object and
        # the package-qualified twin separately; point both at this
        # test's log so no publish can reach the real ``data/board.db``.
        import ralphman.events_log as events_log_pkg
        events_log_pkg.set_default_log(
            events_log_pkg.EventLog(paths.BOARD_DB_FILE))
        self._saved_heartbeat = sse.SSE_HEARTBEAT_SECONDS
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        # The card poller sleeps ``CARD_POLL_INTERVAL`` between sweeps; the
        # 0.5s default would make every card-channel test wait a full
        # interval for its events to surface.
        self._saved_card_poll = board_api.CARD_POLL_INTERVAL
        board_api.CARD_POLL_INTERVAL = 0.01
        sse.sse_shutdown.clear()
        # A previous shutdown_all() may have left the shutdown and poller
        # stop flags set; clear them so new handlers/poller actually run.
        board_api._card_poll_stop.clear()
        with board_api._card_poll_lock:
            board_api._card_watch.clear()

    def tearDown(self):
        events_log.set_default_log(None)
        import ralphman.events_log as events_log_pkg
        events_log_pkg.set_default_log(None)
        sse.sse_shutdown.set()  # unblock any handler still looping
        board_api._stop_card_poller()
        # Wait for the poller to actually observe the stop flag instead of
        # sleeping a fixed interval and hoping it is enough.
        poller = board_api._card_poll_thread
        if poller is not None and poller.is_alive():
            poller.join(timeout=2.0)
        sse.SSE_HEARTBEAT_SECONDS = self._saved_heartbeat
        board_api.CARD_POLL_INTERVAL = self._saved_card_poll
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _run_handler(self, handler):
        thread = threading.Thread(target=server.RalphManHandler._serve_sse,
                                  args=(handler,), daemon=True)
        thread.start()
        return thread

    def _wait_subscribed(self, channel, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if event_bus_module.bus.subscriber_count(channel) >= 1:
                return True
            time.sleep(0.01)
        return False

    def _wait_for(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def _subscribe_queue(self, channel):
        """Bus subscription whose queue is the event-correlated wait.

        Returns the subscriber queue so lifecycle tests can block on the
        exact publishes their actions emit (``queue.get(timeout=...)``
        via :func:`collect_events_until`) instead of polling the wfile's
        buffered bytes. Teardown unsubscribes twice (here and via
        cleanup); ``bus.unsubscribe`` is idempotent.
        """
        return subscribe_with_queue(channel, self.addCleanup)

    def _unsubscribe(self, channel, queue_):
        event_bus_module.bus.unsubscribe(channel, queue_)

    def _create_card(self, title="Card"):
        # Cards must be scoped to a feature; create a fresh one each
        # time so the card is always eligible for the board APIs.
        feature = board_api.create_feature("Feature %s" % title)
        return board_api.create_board_card(title, feature_id=feature["id"])

    def _write_goal_event(self, card, kind="step", payload=None):
        conn = inspect_connect(card["goal_db"])
        try:
            conn.execute(
                "INSERT INTO events (iteration, kind, step, payload, "
                "created) VALUES (?, ?, ?, ?, ?)",
                (1, kind, 0, json.dumps(payload or {"x": 1}), time.time()))
            conn.commit()
        finally:
            conn.close()

    # -- validation --------------------------------------------------------

    def test_board_channel_is_valid(self):
        handler = FakeHandler("/api/events?channel=board")
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed("board"))
            self.assertIsNone(handler.error_status)
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_chats_channel_is_valid(self):
        # The global "chats" channel (chat-list events such as
        # chat_reordered) must be accepted like "board".
        handler = FakeHandler("/api/events?channel=chats")
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed("chats"))
            self.assertIsNone(handler.error_status)
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("chats"), 0)

    def test_invalid_channel_is_400(self):
        handler = FakeHandler("/api/events?channel=nonsense")
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 400)

    def test_unknown_card_channel_is_404(self):
        handler = FakeHandler("/api/events?channel=card-%s" % UNKNOWN_ID)
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 404)

    def test_chat_id_and_channel_together_is_400(self):
        handler = FakeHandler("/api/events?chatId=abc&channel=board")
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 400)

    def test_neither_chat_id_nor_channel_is_400(self):
        handler = FakeHandler("/api/events")
        server.RalphManHandler._serve_sse(handler)
        self.assertEqual(handler.error_status, 400)

    # -- board channel streaming --------------------------------------------

    def test_board_channel_receives_card_lifecycle_publishes(self):
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=board", wfile)
        thread = self._run_handler(handler)
        try:
            queue_ = self._subscribe_queue("board")
            card = self._create_card("Live")
            board_api.move_board_card(card["id"], column="todo")
            board_api.delete_board_card(card["id"])
            # The card's three lifecycle events plus the feature the
            # card creation helper makes; block until every one has
            # been published instead of polling the wfile's bytes.
            events = collect_events_until(queue_, expected=4)
            self.assertTrue(wait_for_frames(
                wfile, (b"event: card_created", b"event: card_moved",
                        b"event: card_deleted")))
            self.assertEqual(
                sorted(e["type"] for e in events),
                ["card_created", "card_deleted", "card_moved",
                 "feature_created"])
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            # The test's own subscription must be gone before the
            # subscriber-count assertions below run.
            self._unsubscribe("board", queue_)
        data = wfile.getvalue()
        self.assertIn(b"event: card_created", data)
        self.assertIn(b"event: card_moved", data)
        self.assertIn(b"event: card_deleted", data)
        self.assertIn(b'"column": "todo"', data)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_board_channel_receives_feature_lifecycle_publishes(self):
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=board", wfile)
        thread = self._run_handler(handler)
        try:
            queue_ = self._subscribe_queue("board")
            feature = board_api.create_feature("Live Feature",
                                               description="d")
            board_api.update_feature(feature["id"], title="Renamed")
            board_api.move_feature(feature["id"], status="running")
            board_api.delete_feature(feature["id"])
            # Each action publishes exactly one board event; block for
            # all four instead of polling the wfile's buffered bytes.
            events = collect_events_until(queue_, expected=4)
            self.assertTrue(wait_for_frames(
                wfile, (b"event: feature_created", b"event: feature_updated",
                        b"event: feature_moved",
                        b"event: feature_deleted")))
            self.assertEqual(
                sorted(e["type"] for e in events),
                ["feature_created", "feature_deleted",
                 "feature_moved", "feature_updated"])
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe("board", queue_)
        data = wfile.getvalue()
        self.assertIn(b"event: feature_created", data)
        self.assertIn(b"event: feature_updated", data)
        self.assertIn(b"event: feature_moved", data)
        self.assertIn(b"event: feature_deleted", data)
        self.assertIn(b"Renamed", data)
        self.assertIn(b'"status": "running"', data)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_board_channel_receives_scheduler_status_publishes(self):
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=board", wfile)
        thread = self._run_handler(handler)
        try:
            queue_ = self._subscribe_queue("board")
            ok, _ = scheduler_service.scheduler_start()
            self.assertTrue(ok)
            ok, _ = scheduler_service.scheduler_stop()
            self.assertTrue(ok)
            # Start and stop each publish one scheduler_status event;
            # block for both instead of polling the wfile's bytes.
            events = collect_events_until(queue_, expected=2)
            self.assertTrue(wait_for_frames(
                wfile, (b'"running": true', b'"running": false')))
            self.assertEqual(
                [e["type"] for e in events],
                ["scheduler_status", "scheduler_status"])
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe("board", queue_)
        data = wfile.getvalue()
        self.assertIn(b'"running": true', data)
        self.assertIn(b'"running": false', data)

    # -- card channel streaming (poll-and-publish) --------------------------

    def test_card_channel_receives_polled_goal_db_events(self):
        card = self._create_card("Polled")
        channel = "card-%s" % card["id"]
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % channel, wfile)
        thread = self._run_handler(handler)
        try:
            queue_ = self._subscribe_queue(channel)
            # The high-water mark is taken at subscribe time, so the
            # event row must be written AFTER the poller watch entry
            # exists; otherwise a slow subscribe thread could take the
            # mark after the row is written and the poller would skip it.
            self.assertTrue(
                self._wait_for(
                    lambda: card["id"] in board_api._card_watch),
                "card was never added to the poller watch list")
            self._write_goal_event(card, kind="iteration",
                                   payload={"note": "hello"})
            # The poller publishes one card_event per new goal-db row;
            # block on the channel queue instead of polling the wfile.
            events = collect_events_until(queue_, timeout=10.0, expected=1)
            self.assertTrue(wait_for_frames(
                wfile, (b"event: card_event", b"hello"), timeout=10.0))
            self.assertEqual([e["type"] for e in events], ["card_event"])
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe(channel, queue_)
        data = wfile.getvalue()
        self.assertIn(b"event: card_event", data)
        self.assertIn(b"hello", data)
        self.assertEqual(
            event_bus_module.bus.subscriber_count(channel), 0)

    def test_card_channel_merges_board_base_layer(self):
        # Board-view multiplexing: a card-<id> connection carries the
        # card's polled event rows AND the board base layer (card_moved,
        # scheduler_status) in one stream.
        card = self._create_card("Merged")
        channel = "card-%s" % card["id"]
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % channel, wfile)
        thread = self._run_handler(handler)
        try:
            card_queue = self._subscribe_queue(channel)
            board_queue = self._subscribe_queue("board")
            # The high-water mark is taken at subscribe time, so the
            # event row must be written AFTER the poller watch entry
            # exists (see the polled-goal-events test).
            self.assertTrue(
                self._wait_for(
                    lambda: card["id"] in board_api._card_watch),
                "card was never added to the poller watch list")
            self._write_goal_event(card, payload={"note": "overlay"})
            board_api.move_board_card(card["id"], column="todo")
            # One polled card_event on the card channel, one card_moved
            # on the board base layer: block for each on its queue
            # instead of polling the wfile for both frames.
            overlay_events = collect_events_until(card_queue, timeout=10.0,
                                                  expected=1)
            self.assertEqual([e["type"] for e in overlay_events],
                             ["card_event"])
            board_events = collect_events_until(board_queue, timeout=10.0,
                                                expected=1)
            self.assertTrue(wait_for_frames(
                wfile, (b"event: card_event", b"overlay",
                        b"event: card_moved"), timeout=10.0))
            self.assertEqual([e["type"] for e in overlay_events],
                             ["card_event"])
            self.assertEqual([e["type"] for e in board_events],
                             ["card_moved"])
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe(channel, card_queue)
            self._unsubscribe("board", board_queue)
        data = wfile.getvalue()
        # The card_event overlay keeps its current shape (raw row).
        self.assertIn(b"event: card_event", data)
        self.assertIn(b"overlay", data)
        # The board base layer arrives wrapped in the {type, data}
        # envelope tagged with its logical channel.
        self.assertIn(b"event: card_moved", data)
        self.assertIn(b'"channel": "board"', data)
        self.assertIn(b'"type": "card_moved"', data)
        self.assertIn(b'"column": "todo"', data)
        # Both subscriptions are cleaned up on exit.
        self.assertEqual(
            event_bus_module.bus.subscriber_count(channel), 0)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_feature_channel_merges_board_base_layer(self):
        # Same multiplexing for feature-<id>: events published on the
        # feature channel plus the board base layer, merged onto the
        # feature-<id> connection in one stream.
        feature = board_api.create_feature("Merged Feature",
                                           description="d")
        channel = board_api._feature_channel(feature["id"])
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % channel, wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(
                self._wait_subscribed("feature-%s" % feature["id"]),
                "never subscribed to the feature channel")
            self.assertTrue(self._wait_subscribed("board"),
                            "never subscribed to the board channel")
            # Subscribe queues directly: the handler's own base-layer
            # subscription is the bus subscriber the publishes below
            # reach, and these queues are the observation points.
            feature_queue = event_bus_module.bus.subscribe(channel)
            board_queue = event_bus_module.bus.subscribe("board")
            board_api._publish_board("board_base_note",
                                     {"note": "base"})
            # Overlay driver: a direct durable publish on the feature
            # channel (the connection the SSE handler multiplexes).
            events_log.publish(channel, "feature_note",
                               {"feature_id": feature["id"],
                                "note": "overlay"})
            # The board event lands on the board base layer and the
            # overlay event lands on the feature channel; block on each
            # on its queue instead of polling the wfile.
            board_events = collect_events_until(board_queue, timeout=10.0,
                                                expected=1)
            self.assertEqual([e["type"] for e in board_events],
                             ["board_base_note"])
            overlay_events = collect_events_until(feature_queue,
                                                  timeout=10.0, expected=1)
            self.assertEqual([e["type"] for e in overlay_events],
                             ["feature_note"])
            self.assertTrue(wait_for_frames(
                wfile, (b"event: feature_note",
                        b'"channel": "board"'), timeout=10.0))
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe(channel, feature_queue)
            self._unsubscribe("board", board_queue)
        data = wfile.getvalue()
        # The feature overlay keeps its raw payload shape.
        self.assertIn(b"event: feature_note", data)
        self.assertIn(b"overlay", data)
        # The board event arrives wrapped and channel-tagged.
        self.assertIn(b'"channel": "board"', data)
        self.assertIn(b'"type": "board_base_note"', data)
        self.assertEqual(
            event_bus_module.bus.subscriber_count(channel), 0)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_card_channel_ignores_events_written_before_subscribe(self):
        card = self._create_card("Old")
        # Write an event row BEFORE anyone subscribes: the high-water
        # mark at subscribe time must skip it.
        self._write_goal_event(card, payload={"stale": True})
        channel = "card-%s" % card["id"]
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % channel, wfile)
        thread = self._run_handler(handler)
        try:
            self.assertTrue(self._wait_subscribed(channel))
            # Wait for the high-water mark to be established at subscribe
            # time, then let several poll cycles pass. With the test
            # ``CARD_POLL_INTERVAL`` (0.01s) a handful of cycles is plenty;
            # the old fixed 1.5s sleep assumed the 0.5s production value.
            self.assertTrue(
                self._wait_for(
                    lambda: board_api._card_watch.get(card["id"]) is not None),
                "card was never added to the poller watch list")
            time.sleep(0.1)
            self.assertNotIn(b"stale", wfile.getvalue())
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
