#!/usr/bin/env python3
"""Tests for durable-queue message parity and the explicit ack contract.

Covers:

* **Parity** — a published event's type is readable from the durable
  row without inspecting the payload; a pre-migration row (``type``
  NULL, no payload stamp) falls back gracefully (``type`` is None, no
  crash); a stamped payload (``publish_transition``) still
  falls back to ``payload["type"]``.
* **Ack contract** (``consumer_loop.consume_rows``) — a handler
  returning ``failed`` does not advance the cursor and the row is
  re-read; a row failing past ``MAX_FAILURES`` lands in the
  ``dead_letter`` store and the cursor advances; ``ignored`` rows are
  acked; a raising handler counts as failed.
* **End-to-end** — the chat consumer under the ack contract: a
  classification that keeps raising is retried, then dead-lettered and
  acked past; an ``ignored`` row (no chatId) is acked.
* **Migration step-up** — a v13 database with old rows steps up to v14
  cleanly: old rows intact with ``type`` NULL, consumers still work.

Run with:  python -m unittest ralphman.tests.consumer.test_consumer_ack_contract -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811

from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman import consumers as consumer_loop  # noqa: E402
from ralphman.consumers import (  # noqa: E402
    HANDLED,
    IGNORED,
    FAILED,
    MAX_FAILURES,
    consume_rows,
)
from ralphman.consumers import chat as chat_consumer  # noqa: E402

class _FakeLog:
    """An in-memory stand-in for :class:`events_log.EventLog`."""

    def __init__(self):
        self.acked = []
        self.parked = []

    def ack(self, consumer, seq):
        self.acked.append(seq)

    def dead_letter(self, consumer, row, attempts, error):
        self.parked.append((consumer, row["seq"], attempts, error))


class ParityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-ack-test-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_published_type_is_readable_without_payload(self):
        """The durable row carries the type in its own column: a
        consumer reads ``row["type"]`` without inspecting the payload."""
        self.log.publish("board", "card.moved", {"cardId": "c1"},
                         bus=None)
        rows = self.log.read_events("parity-consumer")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "card.moved")
        # The payload itself carries no type stamp.
        self.assertNotIn("type", rows[0]["payload"])

    def test_pre_migration_row_falls_back_gracefully(self):
        """A row written before the migration (``type`` NULL, no payload
        stamp) reads back with ``type`` None — no crash."""
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            conn.execute(
                "INSERT INTO events_log (channel, payload, created) "
                "VALUES ('board', '{\"cardId\": \"c1\"}', 1.0)")
        finally:
            conn.close()
        rows = self.log.read_events("parity-consumer")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["type"])
        self.assertEqual(rows[0]["payload"], {"cardId": "c1"})

    def test_stamped_payload_falls_back_to_payload_type(self):
        """A producer that stamps ``type`` into the
        payload but writes no column value still reads back typed."""
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            conn.execute(
                "INSERT INTO events_log (channel, payload, created) "
                "VALUES ('board', '{\"type\": \"card.moved\"}', 1.0)")
        finally:
            conn.close()
        rows = self.log.read_events("parity-consumer")
        self.assertEqual(rows[0]["type"], "card.moved")


class ConsumeRowsTests(unittest.TestCase):
    """The ack contract on :func:`consumer_loop.consume_rows`."""

    def setUp(self):
        # The failure budget is module-level (it must survive across
        # passes); isolate each test from the others.
        consumer_loop._failures.clear()

    def tearDown(self):
        consumer_loop._failures.clear()

    def _row(self, seq, channel="board"):
        return {"seq": seq, "channel": channel, "type": "t",
                "payload": {}}

    def test_ignored_rows_are_acked(self):
        log = _FakeLog()
        rows = [self._row(1), self._row(2)]
        acked = consume_rows(log, "c", rows, lambda row: IGNORED)
        self.assertEqual(acked, 2)
        self.assertEqual(log.acked, [1, 2])
        self.assertEqual(log.parked, [])

    def test_failed_row_does_not_advance_the_cursor(self):
        """A ``failed`` row is not acked: the next pass re-reads it."""
        log = _FakeLog()
        rows = [self._row(1)]
        acked = consume_rows(log, "c", rows, lambda row: FAILED)
        self.assertEqual(acked, 0)
        self.assertEqual(log.acked, [])
        self.assertEqual(log.parked, [])

    def test_failed_rows_between_acked_rows_do_not_wedge_the_batch(self):
        log = _FakeLog()
        rows = [self._row(1), self._row(2), self._row(3)]
        outcomes = {1: HANDLED, 2: FAILED, 3: IGNORED}
        acked = consume_rows(log, "c", rows,
                             lambda row: outcomes[row["seq"]])
        self.assertEqual(acked, 2)
        self.assertEqual(log.acked, [1, 3])

    def test_row_failing_past_the_bound_is_dead_lettered_and_acked(self):
        """A row that fails ``MAX_FAILURES`` times in a row is parked in
        the dead-letter store and acked past."""
        log = _FakeLog()
        row = self._row(7)
        for _attempt in range(1, MAX_FAILURES):
            acked = consume_rows(log, "c", [row], lambda r: FAILED)
            self.assertEqual(acked, 0)
            self.assertEqual(log.acked, [])
            self.assertEqual(log.parked, [])
        # The MAX_FAILURES-th failure parks the row and acks it.
        acked = consume_rows(log, "c", [row], lambda r: FAILED)
        self.assertEqual(acked, 1)
        self.assertEqual(log.acked, [7])
        self.assertEqual(len(log.parked), 1)
        consumer, seq, attempts, error = log.parked[0]
        self.assertEqual((consumer, seq, attempts), ("c", 7, MAX_FAILURES))
        self.assertIn(str(MAX_FAILURES), error)

    def test_raising_handler_counts_as_failed(self):
        log = _FakeLog()
        row = self._row(1)

        def boom(r):
            raise ValueError("poison")

        acked = consume_rows(log, "c", [row], boom)
        self.assertEqual(acked, 0)
        self.assertEqual(log.acked, [])
        # ... and past the bound it dead-letters like any other failure.
        for _ in range(MAX_FAILURES - 1):
            consume_rows(log, "c", [row], boom)
        consume_rows(log, "c", [row], boom)
        self.assertEqual(log.acked, [1])
        self.assertEqual(log.parked[0][1], 1)

    def test_success_after_failure_resets_the_budget(self):
        """The failure count is per consecutive run: a row that fails,
        then succeeds, then fails again starts its budget over."""
        log = _FakeLog()
        row = self._row(1)
        for _ in range(MAX_FAILURES - 1):
            consume_rows(log, "c", [row], lambda r: FAILED)
        consume_rows(log, "c", [row], lambda r: HANDLED)
        self.assertEqual(log.acked, [1])
        # A fresh failure run must not immediately dead-letter.
        acked = consume_rows(log, "c", [row], lambda r: FAILED)
        self.assertEqual(acked, 0)
        self.assertEqual(log.parked, [])


class ChatConsumerAckContractTests(unittest.TestCase):
    """End-to-end: the chat consumer under the ack contract."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-ack-e2e-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _consumer(self, classify_fn):
        class _Store:
            def claim_classification(self, chat_id):
                return True

        consumer = chat_consumer.ChatConsumer(
            store=_Store(), event_log=self.log,
            classify_fn=classify_fn)
        return consumer

    def test_poison_row_is_retried_then_dead_lettered(self):
        calls = []

        def classify(store, chat_id, settings):
            calls.append(chat_id)
            raise RuntimeError("classifier down")

        # The payload shape comes from the contract module.
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.contract.make_chat_classify("chat-1"),
                         bus=None)
        consumer = self._consumer(classify)
        name = chat_consumer.CONSUMER_NAME
        # Passes 1..MAX_FAILURES-1: retried, cursor stays put.
        for _ in range(MAX_FAILURES - 1):
            self.assertEqual(consumer.consume_once(), 0)
            self.assertEqual(self.log.get_cursor(name), 0)
        self.assertEqual(len(calls), MAX_FAILURES - 1)
        # The bound-th pass: dead-lettered and acked past.
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(self.log.get_cursor(name), 1)
        parked = self.log.dead_letters(name)
        self.assertEqual(len(parked), 1)
        self.assertEqual(parked[0]["seq"], 1)
        self.assertEqual(parked[0]["channel"],
                         events_log.CHAT_CLASSIFY_TOPIC)
        self.assertEqual(parked[0]["attempts"], MAX_FAILURES)
        # Nothing left to read.
        self.assertEqual(consumer.consume_once(), 0)

    def test_vanished_chat_row_is_acked_without_retry(self):
        """A chat deleted before/during classification is terminal:
        the job is acked once (no retry burn, no dead-letter, no
        claim-release storm)."""
        calls = []

        def classify(store, chat_id, settings):
            calls.append(chat_id)
            raise chat_consumer.chat_classifier.ChatClassificationGone(
                chat_id)

        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.contract.make_chat_classify("chat-gone"),
                         bus=None)
        consumer = self._consumer(classify)
        self.assertEqual(consumer.consume_once(), 1)
        # Exactly one attempt: the terminal outcome is not retried.
        self.assertEqual(calls, ["chat-gone"])
        self.assertEqual(self.log.get_cursor(chat_consumer.CONSUMER_NAME), 1)
        self.assertEqual(self.log.dead_letters(), [])

    def test_ignored_row_is_acked(self):
        """A row with no chatId is not this consumer's work: acked."""
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         {"nope": True}, bus=None)
        consumer = self._consumer(lambda chat_id: None)
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(self.log.get_cursor(
            chat_consumer.CONSUMER_NAME), 1)
        self.assertEqual(self.log.dead_letters(), [])


class MigrationStepUpTests(unittest.TestCase):
    """A v13 database with old rows steps up to v14 cleanly."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-ack-mig-")
        self.db_path = os.path.join(self.tmpdir, "board.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_v13_steps_up_with_old_rows_intact(self):
        schema = board_migrations.BOARD_SCHEMA
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            # Simulate a live v13 database: apply migrations 1-13 and
            # write an old-style event row (no type column yet).
            partial = migrations.Schema("board", schema.migrations[:13])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            conn.execute(
                "INSERT INTO events_log (channel, payload, created) "
                "VALUES ('board', '{\"cardId\": \"c1\"}', 1.0)")
        finally:
            conn.close()

        # Step up with the full schema: the event-queue migration runs.
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            cols = [r[1] for r in conn.execute(
                "PRAGMA table_info(events_log)")]
            self.assertIn("type", cols)
            # The old row is intact with a NULL type.
            row = conn.execute(
                "SELECT channel, type, payload FROM events_log").fetchone()
            self.assertEqual(row[0], "board")
            self.assertIsNone(row[1])
            self.assertEqual(row[2], '{"cardId": "c1"}')
            self.assertIn("dead_letter", [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")])
        finally:
            conn.close()

        # Consumers still work on the stepped-up database.
        log = events_log.EventLog(self.db_path, journal_mode="OFF")
        rows = log.read_events("parity-consumer")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["type"])
        log.publish("board", "card.moved", {"cardId": "c2"}, bus=None)
        rows = log.read_events("parity-consumer")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["type"], "card.moved")


if __name__ == "__main__":
    unittest.main()
