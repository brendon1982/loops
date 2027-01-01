#!/usr/bin/env python3
"""Tests for the durable event queue (``events_log.py``).

Covers:

* the migration on a fresh database (tables, columns, index) and on an
  existing (v11) database that steps up;
* the producer retrofit: publishing through ``board_api._publish_board``
  writes a durable log row *and* still fans the event out on the
  in-memory bus;
* consumer semantics: read-after-cursor, ack advances the cursor,
  re-reads nothing, and two consumers with independent cursors see the
  same events;
* durability: events written before a "restart" (a new ``EventLog``
  instance on the same file) are still readable;
* pruning: old rows are removed and a lagging cursor is clamped forward
  (the documented reset policy — never stuck).

Run with:  python -m unittest ralphman.tests.events.test_events_log -v
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.board_api
board_api = ralphman.board_api  # noqa: F811
import ralphman.events as event_bus_module
events = ralphman.events  # noqa: F811
import ralphman.events_log
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths
paths = ralphman.paths  # noqa: F811

from tools import sqlite_conn
from ralphman import migrations
from ralphman.migrations import board_migrations

from ralphman.tests.db_template import PathsTemplateMixin

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
from ralphman.tests.paths_snapshot import PATH_ATTRS as _PATH_ATTRS

def _tables(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'"))


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-events-log-test-")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_fresh_database_has_event_queue_tables(self):
        db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
            self.assertIn("events_log", _tables(conn))
            self.assertIn("event_cursors", _tables(conn))
            cols = [r[1] for r in conn.execute(
                "PRAGMA table_info(events_log)")]
            # The durable row carries the event type.
            self.assertEqual(cols, ["seq", "channel", "payload",
                                    "created", "type"])
            cols = [r[1] for r in conn.execute(
                "PRAGMA table_info(event_cursors)")]
            self.assertEqual(cols, ["consumer", "last_seq", "updated"])
            self.assertIn("dead_letter", _tables(conn))
            indexes = sorted(r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND name NOT LIKE 'sqlite_%'"))
            self.assertIn("idx_events_log_created", indexes)
            self.assertIn("idx_dead_letter_consumer", indexes)
        finally:
            conn.close()

    def test_existing_database_migrates_cleanly(self):
        """A v11 database steps up to the latest version and the log
        is usable."""
        db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(db_path, journal_mode="OFF")
        try:
            schema = board_migrations.BOARD_SCHEMA
            partial = migrations.Schema("board", schema.migrations[:11])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertNotIn("events_log", _tables(conn))

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn),
                             schema.latest_version)
            self.assertIn("events_log", _tables(conn))
            self.assertIn("event_cursors", _tables(conn))
            # The log is usable through the real EventLog class.
            log = events_log.EventLog(db_path, journal_mode="OFF")
            seq = log.publish("board", "card_moved", {"cardId": "c1"})
            self.assertEqual(seq, 1)
            rows = log.read_events("consumer-a")
            self.assertEqual([r["seq"] for r in rows], [1])
        finally:
            conn.close()


class EventLogTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-events-log-test-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_publish_writes_row_and_fans_out_on_bus(self):
        bus = event_bus_module.EventBus()
        q = bus.subscribe("board")
        seq = self.log.publish("board", "card_moved", {"cardId": "c1"},
                               bus=bus)
        self.assertEqual(seq, 1)
        # The durable row exists with the right channel/payload.
        rows = self.log.read_events("consumer-a")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["seq"], 1)
        self.assertEqual(rows[0]["channel"], "board")
        # Parity: the durable row carries the event type in its
        # own column — no payload inspection needed.
        self.assertEqual(rows[0]["type"], "card_moved")
        self.assertIsInstance(rows[0]["created"], float)
        # The bus fan-out happened too, in the bus's wrapped shape.
        event = q.get_nowait()
        self.assertEqual(event["chatId"], "board")
        self.assertEqual(event["type"], "card_moved")
        self.assertEqual(event["payload"], {"cardId": "c1"})

    def test_publish_transition_defaults_type_to_topic(self):
        bus = event_bus_module.EventBus()
        q = bus.subscribe(events_log.GOAL_TRANSITION_TOPIC)
        self.log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                    {"goalId": "g1"}, bus=bus)
        rows = self.log.read_events("consumer-a")
        self.assertEqual(rows[0]["channel"], "goal.transition")
        # The type column carries it; the payload stamp stays.
        self.assertEqual(rows[0]["type"], "goal.transition")
        self.assertEqual(rows[0]["payload"]["type"], "goal.transition")
        self.assertEqual(rows[0]["payload"]["goalId"], "g1")
        event = q.get_nowait()
        self.assertEqual(event["type"], "goal.transition")

    def test_read_advances_nothing_until_ack(self):
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.publish("board", "card_updated", {"cardId": "c1"})
        # Reading does not advance the cursor: a second read sees the
        # same events (at-least-once).
        first = self.log.read_events("consumer-a")
        second = self.log.read_events("consumer-a")
        self.assertEqual([r["seq"] for r in first], [1, 2])
        self.assertEqual([r["seq"] for r in second], [1, 2])
        self.assertEqual(self.log.get_cursor("consumer-a"), 0)
        # Acking advances the high-water mark; reading after it sees
        # nothing new.
        self.log.ack("consumer-a", 2)
        self.assertEqual(self.log.get_cursor("consumer-a"), 2)
        self.assertEqual(self.log.read_events("consumer-a"), [])
        # The cursor never moves backwards.
        self.log.ack("consumer-a", 1)
        self.assertEqual(self.log.get_cursor("consumer-a"), 2)

    def test_independent_consumers(self):
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.publish("feature-f1", "feature_note", {"featureId": "f1"})
        # Consumer A acks everything; consumer B has its own cursor and
        # still sees both events.
        self.log.ack("consumer-a", 2)
        self.assertEqual(self.log.read_events("consumer-a"), [])
        rows_b = self.log.read_events("consumer-b")
        self.assertEqual([r["seq"] for r in rows_b], [1, 2])
        self.assertEqual(self.log.get_cursor("consumer-b"), 0)
        # Channel filtering works per consumer.
        rows_a = self.log.read_events("consumer-a", channel="board")
        self.assertEqual([r["seq"] for r in rows_a], [])
        rows_b = self.log.read_events("consumer-b", channel="feature-f1")
        self.assertEqual([r["seq"] for r in rows_b], [2])

    def test_events_survive_a_restart(self):
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.ack("consumer-a", 1)
        # "Restart": a brand-new EventLog instance on the same file.
        restarted = events_log.EventLog(self.db_path, journal_mode="OFF")
        rows = restarted.read_events("consumer-a", after_seq=1)
        self.assertEqual(rows, [])
        restarted.publish("board", "card_updated", {"cardId": "c1"})
        rows = restarted.read_events("consumer-a", after_seq=1)
        self.assertEqual([r["seq"] for r in rows], [2])
        # The cursor survived too.
        self.assertEqual(restarted.get_cursor("consumer-a"), 1)

    def test_prune_removes_old_rows_and_resets_lagging_cursor(self):
        now = time.time()
        old = now - (events_log.RETENTION_DAYS + 1) * 86400.0
        # Two old rows and one fresh row.
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.publish("board", "card_updated", {"cardId": "c1"})
        self.log.publish("board", "card_moved", {"cardId": "c1"})
        conn = sqlite_conn.connect(self.db_path, journal_mode="OFF")
        try:
            conn.execute("UPDATE events_log SET created = ? "
                         "WHERE seq IN (1, 2)", (old,))
            conn.commit()
        finally:
            conn.close()
        self.log.ack("consumer-a", 2)  # cursor points at pruned rows
        deleted = self.log.prune(now=now)
        self.assertEqual(deleted, 2)
        self.assertEqual(self.log.latest_seq(), 3)
        # The lagging cursor is clamped forward (reset policy): the
        # consumer re-reads from the oldest surviving row, never stuck.
        rows = self.log.read_events("consumer-a")
        self.assertEqual([r["seq"] for r in rows], [3])

    def test_reset_lagging_cursors_resets_per_policy(self):
        # Cursor hygiene: the startup validation resets every
        # cursor behind the pruned window per the documented rule
        # (clamp to the oldest surviving seq minus one); cursors inside
        # the window are left untouched.
        self.log.publish("board", "card_created", {"cardId": "c1"})
        self.log.publish("board", "card_updated", {"cardId": "c1"})
        self.log.publish("board", "card_moved", {"cardId": "c1"})
        self.log.ack("lagging", 1)   # behind the pruned window
        self.log.ack("current", 2)   # inside the window
        self.log.ack("ahead", 99)    # ahead of the log: untouched
        # Prune with a row-count cap: rows 1-2 fall out of the window.
        capped = events_log.EventLog(self.db_path, journal_mode="OFF",
                                     max_rows=1)
        deleted = capped.prune()
        self.assertEqual(deleted, 2)
        reset = self.log.reset_lagging_cursors()
        self.assertEqual(reset, {"lagging": {"from": 1, "to": 2}})
        # The lagging cursor was reset: the consumer re-reads from the
        # oldest surviving row and keeps receiving everything after.
        self.assertEqual(self.log.get_cursor("lagging"), 2)
        rows = self.log.read_events("lagging")
        self.assertEqual([r["seq"] for r in rows], [3])
        # The other cursors are untouched.
        self.assertEqual(self.log.get_cursor("current"), 2)
        self.assertEqual(self.log.get_cursor("ahead"), 99)
        # A second call is a no-op (nothing lags any more).
        self.assertEqual(self.log.reset_lagging_cursors(), {})

    def test_prune_failure_is_logged_and_publish_succeeds(self):
        """A failing prune is logged at debug; the publish still lands.

        The best-effort prune used to discard the sqlite error with a
        bare ``pass``. The durable row is committed before the prune
        runs, so the publish result is unaffected either way.
        """
        # The module-level prune throttle may be recent from an earlier
        # publish in this process; open it so this publish prunes.
        from ralphman.events_log import store as _events_log_store
        saved_throttle = _events_log_store._last_prune
        _events_log_store._last_prune = 0.0
        original = self.log.prune

        def boom(now=None):
            raise sqlite3.OperationalError("prune exploded")

        self.log.prune = boom
        try:
            with self.assertLogs("ralphman.events_log",
                                 level="DEBUG") as logs:
                seq = self.log.publish("board", "card_created",
                                       {"cardId": "c1"})
        finally:
            self.log.prune = original
            _events_log_store._last_prune = saved_throttle
        self.assertEqual(seq, 1)
        self.assertEqual(len(self.log.read_events("consumer-a")), 1)
        self.assertTrue(any("prune failed" in r.getMessage()
                            for r in logs.records))
        self.assertIsNotNone(
            [r for r in logs.records if "prune failed" in r.getMessage()][0
                                                             ].exc_info)

    def test_prune_row_count_cap(self):
        log = events_log.EventLog(self.db_path, journal_mode="OFF",
                                  max_rows=5)
        for i in range(10):
            log.publish("board", "card_updated", {"i": i})
        deleted = log.prune()
        self.assertEqual(deleted, 5)
        self.assertEqual(log.latest_seq(), 10)
        rows = log.read_events("consumer-a")
        self.assertEqual([r["seq"] for r in rows], [6, 7, 8, 9, 10])


class ProducerRetrofitTests(PathsTemplateMixin, unittest.TestCase):
    """The retrofit sites in ``board_api`` write durable rows.

    ``board_api._publish_board`` publishes through the module-level
    ``events_log`` helpers, so the tests point the default log at a
    throwaway database (the same seam the other API test modules use)
    and subscribe to the process-wide bus.
    """

    template_journal_mode = "OFF"

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # Point the durable event log at a throwaway database (the same
        # seam the other API test modules use).
        self.log_path = os.path.join(self.tmpdir, "events.db")
        self._bus_subs = {}
        conn = migrations.connect(self.log_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        events_log.set_default_log(events_log.EventLog(
            self.log_path, journal_mode="OFF"))

    def tearDown(self):
        events_log.set_default_log(None)
        self._drain_bus()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _drain_bus(self):
        """Unsubscribe every queue still on the process-wide bus.

        Tests here subscribe directly to ``event_bus_module.bus`` and the
        production publish paths subscribe on their own; if any queue is
        left registered it leaks into later test modules (e.g. an SSE
        test asserting a zero board-subscriber count).
        """
        for channel in list(self._bus_subs):
            for q in self._bus_subs[channel]:
                event_bus_module.bus.unsubscribe(channel, q)

    def _subscribe(self, channel):
        q = event_bus_module.bus.subscribe(channel)
        self._bus_subs.setdefault(channel, []).append(q)
        return q

    def test_publish_board_writes_durable_row_and_fans_out(self):
        q = self._subscribe(board_api.BOARD_CHANNEL)
        board_api._publish_board("card_moved", {"cardId": "c1"})
        rows = events_log.read_events("consumer-a", channel="board")
        self.assertEqual(len(rows), 1)
        # Producers stamp the event type into the payload so the
        # durable row carries it (the watch dispatcher reads payload["type"]).
        self.assertEqual(rows[0]["payload"],
                         {"cardId": "c1", "type": "card_moved"})
        event = q.get_nowait()
        self.assertEqual(event["chatId"], "board")
        self.assertEqual(event["type"], "card_moved")


if __name__ == "__main__":
    unittest.main()
