#!/usr/bin/env python3
"""Tests for the shared board_api helpers (``board_api/_common.py``).

Covers the logging discipline on the best-effort durable
publish helpers: a failing ``events_log.publish_transition`` must not
propagate (the watch dispatcher's sweep backstop is the safety net),
but it must leave a debug-level record so the failure is findable.

Run with:  python -m unittest ralphman.tests.board.test_board_api_common -v
"""

import logging
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401
from ralphman.board_api import _common as common  # noqa: E402


class PublishTransitionLoggingTest(unittest.TestCase):
    def _collector(self, logger_name):
        records = []

        class _Collector(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger_obj = logging.getLogger(logger_name)
        collector = _Collector()
        logger_obj.addHandler(collector)
        # The logger's effective level would filter DEBUG before the
        # handler sees it; drop it to DEBUG for the test and restore.
        original_level = logger_obj.level
        logger_obj.setLevel(logging.DEBUG)
        self.addCleanup(logger_obj.removeHandler, collector)
        self.addCleanup(logger_obj.setLevel, original_level)
        return records

    def test_goal_transition_publish_failure_logs_debug_and_swallows(self):
        """A failing goal-transition publish stays best-effort
        (no exception escapes) but logs at debug with the card id."""
        records = self._collector("ralphman.board_api")
        with mock.patch.object(common.events_log, "publish_transition",
                               side_effect=RuntimeError("publish exploded")):
            # Must not raise: the swallow (and the sweep backstop) stay.
            common._publish_goal_transition("card-42")
        self.assertTrue(any("card-42" in r.getMessage() for r in records))
        self.assertTrue(all(r.levelno == logging.DEBUG for r in records))
        self.assertTrue(any(r.exc_info is not None
                            and "publish exploded" in str(r.exc_info[1])
                            for r in records))

    def test_feature_transition_publish_failure_logs_debug_and_swallows(self):
        """Same best-effort contract for the feature topic."""
        records = self._collector("ralphman.board_api")
        with mock.patch.object(common.events_log, "publish_transition",
                               side_effect=RuntimeError("publish exploded")):
            common._publish_feature_transition("feat-7")
        self.assertTrue(any("feat-7" in r.getMessage() for r in records))
        self.assertTrue(all(r.levelno == logging.DEBUG for r in records))


if __name__ == "__main__":
    unittest.main()
