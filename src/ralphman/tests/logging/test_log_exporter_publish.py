#!/usr/bin/env python3
"""The ``runs_updated`` notify the log exporter publishes on flush.

Split out of ``test_log_exporter.py`` by cohesion: the file-mirror
tests live there, the SSE notify contract lives here. The exporter
publishes on the process-wide bus whenever a flush pass actually
appended rows, so the logs view can refetch instead of polling. These
tests swap the bus module attribute for a fake so the publish is
observable without any real subscribers.

Run with:  python -m pytest ralphman/tests/logging/test_log_exporter_publish.py
"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from log_exporter import RUNS_CHANNEL, RUNS_UPDATED_EVENT, format_run_id  # noqa: E402
from ralphman import log_exporter as log_exporter_module  # noqa: E402
from test_log_exporter import (  # noqa: E402
    ExporterTestBase,
    read_jsonl,
)


class PublishTest(ExporterTestBase):
    class _FakeBus:
        def __init__(self):
            self.calls = []

        def publish(self, channel, event_type, payload):
            self.calls.append((channel, event_type, dict(payload)))

    def setUp(self):
        super().setUp()
        self.fake_bus = self._FakeBus()
        original = log_exporter_module.event_bus_module
        self.addCleanup(setattr, original, "bus", original.bus)
        original.bus = self.fake_bus

    def _runs_calls(self) -> list:
        """Only the exporter's own ``runs``-channel publishes.

        Creating a feature or card publishes unrelated ``board``
        channel events onto the same process-wide bus; they are not
        what this test class is about.
        """
        return [c for c in self.fake_bus.calls if c[0] == RUNS_CHANNEL]

    def test_flush_that_appends_rows_publishes_runs_updated(self):
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.emit(goal_db, 1, "tool_result", 1, {"result": "ok"})

        exported = self.exporter.flush_once()
        self.assertEqual(exported, 2)
        calls = self._runs_calls()
        self.assertEqual(len(calls), 1)
        channel, event_type, payload = calls[0]
        self.assertEqual(channel, RUNS_CHANNEL)
        self.assertEqual(event_type, RUNS_UPDATED_EVENT)
        self.assertIn("runId", payload)
        self.assertEqual(payload["lastSeq"], self.exporter._last_processed_seq)
        self.assertEqual(payload["lastSeq"], 2)

    def test_flush_that_writes_nothing_publishes_nothing(self):
        # A second pass over already-exported events writes no rows.
        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})
        self.assertEqual(self.exporter.flush_once(), 1)
        self.fake_bus.calls.clear()

        self.assertEqual(self.exporter.flush_once(), 0)
        self.assertEqual(self._runs_calls(), [])

    def test_broken_bus_does_not_break_the_export(self):
        class _BrokenBus:
            def publish(self, channel, event_type, payload):
                raise RuntimeError("bus down")

        original = log_exporter_module.event_bus_module
        original_bus = original.bus
        original.bus = _BrokenBus()
        self.addCleanup(setattr, original, "bus", original_bus)

        card = self.make_card(started_at=1700000000.0)
        goal_db = card["goal_db"]
        self.emit(goal_db, 1, "iteration_start", None, {"model": "m"})

        exported = self.exporter.flush_once()
        self.assertEqual(exported, 1)
        # The durable operation completed: rows are on disk and the
        # high-water mark advanced.
        run_dir = os.path.join(
            self.target_root, format_run_id(1700000000.0))
        self.assertEqual(len(read_jsonl(
            os.path.join(run_dir, "iter-01.jsonl"))), 1)
        self.assertEqual(self.last_seq(goal_db), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
