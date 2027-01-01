#!/usr/bin/env python3
"""Durability tests for the consumer loop's bookkeeping and thread survival.

The observed production failure: a transient ``sqlite3.OperationalError:
disk I/O error`` inside ``log.ack`` escaped ``consume_rows`` (the ack
sat outside any protection), propagated through ``_work_once`` into
``ThreadedService._run``, and killed the consumer thread permanently —
the cursor froze and every queued job went unread forever.

Covers the hardened contract:

* **Ack failure** — a fake log whose ``ack`` raises on a specific seq:
  the row is not lost (the cursor has not advanced past it), the
  remaining rows of the same pass still run, and the next pass re-reads
  and re-acks the row.
* **Dead-letter failure** — a fake log whose ``dead_letter`` raises:
  the row is retried, the pass survives, and the dead letter lands on a
  later pass when the store recovers.
* **BaseException escape** — per the chosen policy in
  :meth:`threaded_service.ThreadedService._run` (catch ``BaseException``
  per pass, keep looping): a handler raising a ``KeyboardInterrupt``-
  like class does not kill the thread; the thread only dies on stop.

Run with:  python -m unittest ralphman.tests.consumer.test_consumer_bookkeeping_durability -v
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.consumers import chat as chat_consumer  # noqa: E402
import ralphman.consumers as consumer_loop  # noqa: E402
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811

from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman.consumers import (  # noqa: E402
    FAILED,
    HANDLED,
    IGNORED,
    MAX_FAILURES,
    consume_rows,
)
from ralphman.threaded_service import ThreadedService  # noqa: E402

class _FakeLog:
    """An in-memory stand-in for :class:`events_log.EventLog`.

    ``fail_ack_on`` / ``fail_dead_letter_on`` make the named seq's
    ``ack`` / ``dead_letter`` raise (the transient store failure);
    clearing the set simulates the store recovering.
    """

    def __init__(self):
        self.acked = []
        self.parked = []
        self.fail_ack_on = set()
        self.fail_dead_letter_on = set()

    def ack(self, consumer, seq):
        if seq in self.fail_ack_on:
            raise OSError("disk I/O error")
        self.acked.append(seq)

    def dead_letter(self, consumer, row, attempts, error):
        if row["seq"] in self.fail_dead_letter_on:
            raise OSError("disk I/O error")
        self.parked.append((consumer, row["seq"], attempts, error))


def _row(seq, channel="board"):
    return {"seq": seq, "channel": channel, "type": "t", "payload": {}}


class _Poison(BaseException):
    """A ``KeyboardInterrupt``-like escape: not an ``Exception``."""


class AckFailureTests(unittest.TestCase):
    """A raising ``log.ack`` is a pass-level failure, not a thread killer."""

    def setUp(self):
        consumer_loop._failures.clear()

    def tearDown(self):
        consumer_loop._failures.clear()

    def test_ack_failure_does_not_lose_the_row_and_the_next_pass_reacks(self):
        log = _FakeLog()
        log.fail_ack_on = {1}
        rows = [_row(1), _row(2)]
        # Pass 1: the ack for seq 1 raises; seq 2 still acks (the
        # remaining rows of the same pass are not aborted).
        acked = consume_rows(log, "c", rows, lambda row: HANDLED)
        self.assertEqual(acked, 1)
        self.assertEqual(log.acked, [2])
        # Pass 2 (the store recovered): the row is re-read and re-acked.
        # Rows are processed in order, so seq 2 (already acked in pass 1
        # but re-read here — the fake log does not track the cursor) acks
        # first, then the recovered seq 1.
        log.fail_ack_on = set()
        acked = consume_rows(log, "c", rows, lambda row: HANDLED)
        self.assertEqual(acked, 2)
        self.assertEqual(log.acked, [2, 1, 2])

    def test_ack_failure_on_ignored_row_counts_as_failed(self):
        """The ack failure demotes the outcome to failed: the row is
        retried, not silently dropped."""
        log = _FakeLog()
        log.fail_ack_on = {3}
        rows = [_row(3)]
        acked = consume_rows(log, "c", rows, lambda row: IGNORED)
        self.assertEqual(acked, 0)
        self.assertEqual(log.acked, [])
        log.fail_ack_on = set()
        acked = consume_rows(log, "c", rows, lambda row: IGNORED)
        self.assertEqual(acked, 1)
        self.assertEqual(log.acked, [3])

    def test_ack_failure_is_logged_with_consumer_seq_and_channel(self):
        log = _FakeLog()
        log.fail_ack_on = {5}
        with self.assertLogs("ralphman.c", level=logging.ERROR) as captured:
            consume_rows(log, "c", [_row(5, channel="chat.classify")],
                         lambda row: HANDLED)
        joined = "\n".join(captured.output)
        self.assertIn("c", joined)
        self.assertIn("5", joined)
        self.assertIn("chat.classify", joined)


class DeadLetterFailureTests(unittest.TestCase):
    """A raising ``log.dead_letter`` retries the row; the park lands later."""

    def setUp(self):
        consumer_loop._failures.clear()

    def tearDown(self):
        consumer_loop._failures.clear()

    def test_dead_letter_failure_retries_and_lands_when_the_store_recovers(self):
        log = _FakeLog()
        row = _row(7)
        # Fail MAX_FAILURES-1 times so the bound is reached.
        for _ in range(MAX_FAILURES - 1):
            self.assertEqual(
                consume_rows(log, "c", [row], lambda r: FAILED), 0)
        # The bound-th pass: the dead-letter write raises. The row is
        # not parked, not acked, and the pass survives.
        log.fail_dead_letter_on = {7}
        acked = consume_rows(log, "c", [row], lambda r: FAILED)
        self.assertEqual(acked, 0)
        self.assertEqual(log.acked, [])
        self.assertEqual(log.parked, [])
        # The store recovers: the next pass retries the row and the
        # dead letter lands (the failure budget was kept).
        log.fail_dead_letter_on = set()
        acked = consume_rows(log, "c", [row], lambda r: FAILED)
        self.assertEqual(acked, 1)
        self.assertEqual(log.acked, [7])
        self.assertEqual(len(log.parked), 1)
        self.assertEqual(log.parked[0][:2], ("c", 7))

    def test_dead_letter_ack_failure_also_retries(self):
        """The dead letter parks but the follow-up ack raises: the row
        is retried and re-parked/re-acked on a later pass."""
        log = _FakeLog()
        row = _row(9)
        for _ in range(MAX_FAILURES - 1):
            consume_rows(log, "c", [row], lambda r: FAILED)
        log.fail_ack_on = {9}
        acked = consume_rows(log, "c", [row], lambda r: FAILED)
        self.assertEqual(acked, 0)
        # The store recovers: the row is retried and finally acked past.
        log.fail_ack_on = set()
        acked = consume_rows(log, "c", [row], lambda r: FAILED)
        self.assertEqual(acked, 1)
        self.assertEqual(log.acked, [9])


class ThreadSurvivalTests(unittest.TestCase):
    """The ``ThreadedService._run`` policy: the thread only dies on stop."""

    def _service(self, work_fn, poll_interval=0.01):
        service = ThreadedService(name="ralphman-test-service",
                                  poll_interval=poll_interval,
                                  abandon_log="test service")
        service._work_once = work_fn  # noqa: SLF001
        return service

    def test_baseexception_escape_does_not_kill_the_thread(self):
        calls = []
        poison_once = {"done": False}

        def work():
            calls.append(1)
            if not poison_once["done"]:
                poison_once["done"] = True
                raise _Poison("keyboard-like escape")

        service = self._service(work)
        service.start()
        try:
            deadline = time.time() + 5.0
            while time.time() < deadline and len(calls) < 2:
                time.sleep(0.01)
            # The thread survived the BaseException escape and kept
            # looping: a second pass ran.
            self.assertGreaterEqual(len(calls), 2)
            self.assertTrue(service.is_running)
        finally:
            service.stop(timeout=2.0)
        self.assertFalse(service.is_running)

    def test_critical_log_is_emitted_for_the_baseexception_escape(self):
        def work():
            raise _Poison("keyboard-like escape")

        service = self._service(work)
        with self.assertLogs("ralphman.test-service",
                             level=logging.CRITICAL) as captured:
            service.start()
            deadline = time.time() + 5.0
            while time.time() < deadline and not captured.output:
                time.sleep(0.01)
            service.stop(timeout=2.0)
        self.assertTrue(captured.output)
        self.assertIn("BaseException", captured.output[0])

    def test_stop_event_still_ends_the_thread(self):
        service = self._service(lambda: None)
        service.start()
        self.assertTrue(service.is_running)
        service.stop(timeout=2.0)
        self.assertFalse(service.is_running)


class ChatConsumerThreadSurvivalTests(unittest.TestCase):
    """End-to-end: a ``BaseException``-raising classify does not kill the
    chat consumer thread; the row is retried on the next pass."""

    def test_baseexception_handler_keeps_the_consumer_thread_alive(self):
        calls = []

        def classify(store, chat_id, settings):
            calls.append(chat_id)
            raise _Poison("keyboard-like escape")

        class _Store:
            def claim_classification(self, chat_id):
                return True

        tmpdir = tempfile.mkdtemp(prefix="ralphman-durability-")
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        db_path = os.path.join(tmpdir, "board.db")
        conn = migrations.connect(db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        log = events_log.EventLog(db_path, journal_mode="OFF")
        log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                    events_log.CHAT_CLASSIFY_TOPIC,
                    events_log.contract.make_chat_classify("chat-1"),
                    bus=None)
        consumer = chat_consumer.ChatConsumer(
            store=_Store(), event_log=log, classify_fn=classify,
            poll_interval=0.01)
        consumer.start()
        try:
            deadline = time.time() + 5.0
            while time.time() < deadline and len(calls) < 2:
                time.sleep(0.01)
            # The thread survived: the handler ran again on a later
            # pass (the row was not lost).
            self.assertGreaterEqual(len(calls), 2)
            self.assertTrue(consumer.is_running)
        finally:
            consumer.stop(timeout=2.0)
        self.assertFalse(consumer.is_running)


if __name__ == "__main__":
    unittest.main()
