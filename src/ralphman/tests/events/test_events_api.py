#!/usr/bin/env python3
"""Endpoint tests for the events-queue read API.

Covers ``GET /api/events/queue`` (rows newest-last, limit cap, channel
filter, ``after_seq``, cursors included) and ``GET /api/events/dead-letter``
(rows returned, graceful degradation when the dead-letter store is
absent). Follows the ``test_server_static.py`` harness pattern: a real
``ThreadingHTTPServer`` over ``RalphManHandler``, with the durable log
pointed at a throwaway migrated database via
``events_log.set_default_log``.

Run with:  python -m unittest ralphman.tests.events.test_events_api -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811

from tools import sqlite_conn  # noqa: E402
from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402


class EventsApiTest(unittest.TestCase):
    """HTTP-level tests for /api/events/queue and /api/events/dead-letter."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-events-api-test-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")
        events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -------------------------------------------------------------

    def _get(self, path: str):
        with urllib.request.urlopen(self.base + path) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _publish(self, channel: str, event_type: str, payload: dict) -> int:
        # bus=None: the durable row is what matters here; no SSE fan-out.
        return self.log.publish(channel, event_type, payload, bus=None)

    # -- /api/events/queue ----------------------------------------------------

    def test_rows_returned_newest_last(self):
        self._publish("board", "card_created", {"type": "card_created",
                                                "n": 1})
        self._publish("board", "card_updated", {"type": "card_updated",
                                                "n": 2})
        self._publish("feature-x", "pipeline_event", {"type": "pipeline_event",
                                                      "n": 3})
        body = self._get("/api/events/queue")
        seqs = [r["seq"] for r in body["rows"]]
        self.assertEqual(seqs, sorted(seqs))  # newest last
        self.assertEqual(len(seqs), 3)
        first = body["rows"][0]
        self.assertEqual(first["channel"], "board")
        self.assertEqual(first["type"], "card_created")
        self.assertEqual(first["payload"]["n"], 1)
        self.assertIn("created", first)

    def test_type_falls_back_to_payload_stamp(self):
        # A row written without the type column (pre-migration shape):
        # the reader falls back to payload["type"].
        conn = sqlite_conn.connect(self.db_path, journal_mode="OFF")
        try:
            conn.execute(
                "INSERT INTO events_log (channel, type, payload, created) "
                "VALUES (?, NULL, ?, 1.0)",
                ("board", json.dumps({"type": "legacy_stamp"})))
            conn.commit()
        finally:
            conn.close()
        body = self._get("/api/events/queue")
        self.assertEqual(body["rows"][0]["type"], "legacy_stamp")

    def test_limit_caps_rows_newest_kept(self):
        for i in range(5):
            self._publish("board", "card_created", {"type": "card_created",
                                                    "n": i})
        body = self._get("/api/events/queue?limit=2")
        seqs = [r["seq"] for r in body["rows"]]
        self.assertEqual(len(seqs), 2)
        # The cap keeps the *newest* rows, newest last.
        self.assertEqual(seqs, [4, 5])

    def test_limit_hard_cap_enforced(self):
        for i in range(3):
            self._publish("board", "card_created", {"type": "card_created",
                                                    "n": i})
        body = self._get("/api/events/queue?limit=99999")
        # Hard cap (2000) never errors; only 3 rows exist.
        self.assertEqual(len(body["rows"]), 3)

    def test_channel_filter(self):
        self._publish("board", "card_created", {"type": "card_created"})
        self._publish("feature-x", "pipeline_event",
                      {"type": "pipeline_event"})
        self._publish("feature-x", "pipeline_run_started",
                      {"type": "pipeline_run_started"})
        body = self._get("/api/events/queue?channel=feature-x")
        self.assertEqual([r["channel"] for r in body["rows"]],
                         ["feature-x", "feature-x"])

    def test_after_seq_filter(self):
        first = self._publish("board", "card_created", {"type": "card_created"})
        self._publish("board", "card_updated", {"type": "card_updated"})
        self._publish("board", "card_deleted", {"type": "card_deleted"})
        body = self._get("/api/events/queue?after_seq=%d" % first)
        self.assertEqual([r["seq"] for r in body["rows"]], [first + 1,
                                                            first + 2])

    def test_cursors_included(self):
        self._publish("board", "card_created", {"type": "card_created"})
        self.log.ack("consumer-a", 1)
        self.log.ack("consumer-b", 0)
        body = self._get("/api/events/queue")
        self.assertEqual(body["cursors"], {"consumer-a": 1, "consumer-b": 0})

    def test_bad_params_rejected(self):
        for query in ("limit=abc", "after_seq=abc", "after_seq=-1"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(
                    self.base + "/api/events/queue?" + query)
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()  # avoid a ResourceWarning on cleanup

    # -- /api/events/dead-letter ----------------------------------------------

    def test_dead_letter_rows_returned(self):
        seq = self._publish("board", "card_created", {"type": "card_created"})
        self.log.dead_letter("consumer-a",
                             {"seq": seq, "channel": "board",
                              "type": "card_created",
                              "payload": {"type": "card_created"}},
                             attempts=3, error="boom")
        body = self._get("/api/events/dead-letter")
        self.assertTrue(body["available"])
        self.assertEqual(len(body["rows"]), 1)
        row = body["rows"][0]
        self.assertEqual(row["consumer"], "consumer-a")
        self.assertEqual(row["seq"], seq)
        self.assertEqual(row["channel"], "board")
        self.assertEqual(row["payload"], {"type": "card_created"})
        self.assertIn("created", row)
        self.assertIn("error", row)

    def test_dead_letter_limit(self):
        for i in range(3):
            self.log.dead_letter("consumer-a", {"seq": i + 1,
                                                "channel": "board",
                                                "type": "t",
                                                "payload": {}},
                                 attempts=1, error="e%d" % i)
        body = self._get("/api/events/dead-letter?limit=2")
        self.assertEqual(len(body["rows"]), 2)
        # The cap keeps the newest parked rows.
        self.assertEqual([r["seq"] for r in body["rows"]], [2, 3])

    def test_dead_letter_degrades_when_store_absent(self):
        # Drop the dead_letter table: the endpoint must degrade
        # gracefully (empty rows + available=false), never 404/500.
        conn = sqlite_conn.connect(self.db_path, journal_mode="OFF")
        try:
            conn.execute("DROP TABLE dead_letter")
            conn.commit()
        finally:
            conn.close()
        body = self._get("/api/events/dead-letter")
        self.assertEqual(body["rows"], [])
        self.assertFalse(body["available"])
        self.assertIn("note", body)


if __name__ == "__main__":
    unittest.main()
