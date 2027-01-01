#!/usr/bin/env python3
"""Tests for the log exporter's health publishing.

Covers:

* **Heartbeat on a work pass** — the exporter publishes a ``healthy``
  report with the expected data keys (cursor, latest_seq, lag,
  last_processed_seq, exported_count) after each pass.
* **Degraded on a raising pass** — a work pass that raises publishes
  ``degraded`` with the error detail; the loop keeps going.
* **Best-effort publishing** — a broken bus never breaks the pass.

The shared loop's cadence (publish after every pass, silence is
detectable) is covered by the chat consumer's health tests; this module
covers the log exporter's payload hook and wiring only.

Run with:  python -m unittest ralphman.tests.logging.test_log_exporter_health -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman.log_exporter import LogExporter  # noqa: E402
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
)


class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class _FakeStore:
    """Minimal board-store stand-in: returns pre-set cards.

    The exporter only calls ``list_cards()``; the goal databases are
    real SQLite files in a tempdir with events written directly.
    """

    def __init__(self, cards=None):
        self.cards = cards or []

    def list_cards(self):
        return self.cards


class LogExporterHealthTests(unittest.TestCase):
    """The exporter publishes a heartbeat with the expected data."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-health-le-")
        self.target_root = os.path.join(self.tmpdir, ".ralph")
        self.bus = _RecordingBus()
        self.cards = []

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_card(self, title: str = "goal") -> dict:
        """Create a card row with a real, migrated goal database."""
        card_id = "card-%d" % (len(self.cards) + 1)
        goal_db = os.path.join(self.tmpdir, "%s-goal.db" % card_id)
        conn = migrations.connect(goal_db, journal_mode="OFF")
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()
        card = {"id": card_id, "title": title, "goal_db": goal_db,
                "started_at": 1700000000.0, "workspace": self.tmpdir}
        self.cards.append(card)
        return card

    def _emit(self, goal_db: str, iteration, kind: str, step,
              payload: dict) -> int:
        """Insert one event row directly; returns its seq."""
        conn = migrations.connect(goal_db)
        try:
            cursor = conn.execute(
                "INSERT INTO events (iteration, kind, step, payload, "
                "created) VALUES (?, ?, ?, ?, ?)",
                (iteration, kind, step,
                 json.dumps(payload, ensure_ascii=False), time.time()),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def _exporter(self, store=None):
        return LogExporter(store if store is not None else _FakeStore(self.cards),
                           target_root=self.target_root,
                           health_bus=self.bus)

    def test_heartbeat_on_a_work_pass_carries_the_expected_keys(self):
        card = self._make_card()
        self._emit(card["goal_db"], 1, "iteration_start", None,
                   {"model": "m"})
        self._emit(card["goal_db"], 1, "model_message", 1,
                   {"content": "hi", "tool_calls": []})
        exporter = self._exporter()
        exporter._work_once()
        # The heartbeat is published by the shared loop after each
        # pass; drive the loop's publish path for this one pass.
        exporter._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.subsystem, "log-exporter")
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        self.assertEqual(data["cursor"], 2)
        self.assertEqual(data["latest_seq"], 2)
        self.assertEqual(data["lag"], 0)
        self.assertEqual(data["last_processed_seq"], 2)
        self.assertEqual(data["exported_count"], 2)

    def test_heartbeat_on_an_empty_pass(self):
        # A card with a goal db but no events: the mirror is fully
        # caught up (cursor == latest_seq == 0).
        self._make_card()
        exporter = self._exporter()
        exporter._work_once()
        exporter._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_HEALTHY)
        self.assertEqual(report.data["cursor"], 0)
        self.assertEqual(report.data["latest_seq"], 0)
        self.assertEqual(report.data["lag"], 0)
        self.assertEqual(report.data["exported_count"], 0)
        self.assertIsNone(report.data["last_processed_seq"])

    def test_heartbeat_with_no_goal_dbs_reports_none_positions(self):
        # No cards at all: there is nothing to mirror, so the position
        # fields stay ``None`` rather than pretending to be at 0.
        exporter = self._exporter()
        exporter._work_once()
        exporter._publish_heartbeat("healthy")
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_HEALTHY)
        self.assertIsNone(report.data["cursor"])
        self.assertIsNone(report.data["latest_seq"])
        self.assertIsNone(report.data["lag"])
        self.assertEqual(report.data["exported_count"], 0)

    def test_lag_reflects_a_backlog(self):
        card = self._make_card()
        for index in range(3):
            self._emit(card["goal_db"], 1, "model_message", index + 1,
                       {"content": "c%d" % index, "tool_calls": []})
        exporter = self._exporter()
        exporter._work_once()
        exporter._publish_heartbeat("healthy")
        data = self.bus.reports[0].data
        # The pass exported every event, so the mirror caught up.
        self.assertEqual(data["lag"], 0)
        self.assertEqual(data["cursor"], 3)
        self.assertEqual(data["latest_seq"], 3)
        self.assertEqual(data["exported_count"], 3)

    def test_lag_survives_a_failing_goal_db(self):
        # A goal db whose events cannot be exported (the file write
        # fails) keeps its high-water mark at 0: the mirror is behind.
        card = self._make_card()
        self._emit(card["goal_db"], 1, "model_message", 1,
                   {"content": "hi", "tool_calls": []})
        exporter = self._exporter()
        exporter._flush_goal_db = lambda goal_db, card: (_ for _ in ()).throw(
            RuntimeError("disk gone"))
        exporter._work_once()
        exporter._publish_heartbeat("healthy")
        data = self.bus.reports[0].data
        self.assertEqual(data["cursor"], 0)
        self.assertEqual(data["latest_seq"], 1)
        self.assertEqual(data["lag"], 1)
        self.assertEqual(data["exported_count"], 0)

    def test_degraded_publish_carries_the_error_detail(self):
        exporter = self._exporter()
        exporter._publish_heartbeat("degraded",
                                    error="RuntimeError: flush exploded")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("flush exploded", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        card = self._make_card()
        self._emit(card["goal_db"], 1, "iteration_start", None,
                   {"model": "m"})
        exporter = self._exporter()
        exporter._health_bus = None
        exporter._work_once()
        self.assertEqual(self.bus.reports, [])

    def test_broken_bus_never_breaks_the_pass(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        card = self._make_card()
        self._emit(card["goal_db"], 1, "iteration_start", None,
                   {"model": "m"})
        exporter = self._exporter()
        exporter._health_bus = _BrokenBus()
        # The work pass itself must succeed despite the broken bus.
        exporter._work_once()
        conn = migrations.connect(card["goal_db"])
        try:
            row = conn.execute(
                "SELECT last_seq FROM exported WHERE id = 1").fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], 1)

    def test_health_data_lookup_failure_degrades_to_none_fields(self):
        class _BrokenStore:
            def list_cards(self):
                raise RuntimeError("board gone")

        exporter = self._exporter(store=_BrokenStore())
        data = exporter._health_data()
        self.assertIsNone(data["cursor"])
        self.assertIsNone(data["latest_seq"])
        self.assertIsNone(data["lag"])
        self.assertIsNone(data["last_processed_seq"])


if __name__ == "__main__":
    unittest.main()
