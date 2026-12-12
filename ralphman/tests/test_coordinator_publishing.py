#!/usr/bin/env python3
"""Failure-logging tests for the coordinator's best-effort publish
helpers (``ralphman/coordinator/publishing.py``).

Every publish path is deliberately best-effort (the swallow stays),
but each swallowed failure must emit a log record so it is
diagnosable after the fact:

* ``publish_reviewable`` — warning level, naming the feature id
  (an unexpected failure on a path that should not fail);
* ``publish_pipeline`` / ``publish_event_row`` — debug level,
  naming the feature id and the event type (deliberate
  best-effort fallbacks).

Run with:  python -m unittest ralphman.tests.test_coordinator_publishing -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
    _pkg_events_log,
    events_log,
)

try:
    from ralphman.coordinator import publishing
except ImportError:  # running with ralphman/ itself on sys.path
    import publishing


class _BoomLog:
    """A durable log whose ``publish`` always raises."""

    def publish(self, channel, event_type, payload):
        raise RuntimeError("event bus hiccuped")


class PublishFailureLoggingTest(CoordinatorTestBase):
    """The swallowed publish failures must still leave a log record."""

    def setUp(self):
        super().setUp()
        # ``publishing.py`` binds the package-qualified
        # ``ralphman.events_log`` module object; break its default
        # log so every durable publish raises.
        self._pkg_log = _pkg_events_log
        self.assertIsNotNone(self._pkg_log,
                             "the package-qualified events_log module "
                             "must be importable for this test")

    def tearDown(self):
        self._pkg_log.set_default_log(self.log)
        super().tearDown()

    def _break_durable_publish(self):
        # ``publishing.py``'s try-branch binds the package-qualified
        # ``ralphman.events_log`` when the parent dir is importable
        # (the parallel runner's convention), but the top-level
        # ``events_log`` otherwise (the sequential runner's
        # convention); ``board_api._common`` may bind either twin.
        # Break every candidate so the durable publish always raises.
        candidates = [_pkg_events_log, events_log, publishing.events_log]
        # ``board_api`` may be the package (whose ``_common`` binds
        # the events_log module) or the flat module itself.
        common = getattr(publishing.board_api_module, "_common", None)
        if common is not None:
            candidates.append(getattr(common, "events_log", None))
        else:
            candidates.append(
                getattr(publishing.board_api_module, "events_log", None))
        for module in candidates:
            if module is not None:
                module.set_default_log(_BoomLog())

    def test_publish_reviewable_logs_warning_on_failure(self):
        feature = self.make_feature(status="reviewing")
        card = self.make_card(feature_id=feature["id"])
        self._break_durable_publish()
        with self.assertLogs("ralphman.coordinator", level="WARNING") as cap:
            # The hook must not raise into the scheduler.
            publishing.publish_reviewable(feature["id"], card)
        joined = "\n".join(cap.output)
        self.assertIn(feature["id"], joined)
        self.assertIn("feature.reviewable", joined)

    def test_publish_pipeline_logs_debug_on_failure(self):
        feature = self.make_feature()
        self._break_durable_publish()
        with self.assertLogs("ralphman.coordinator", level="DEBUG") as cap:
            publishing.publish_pipeline(feature["id"], "pipeline_step",
                                        {"featureId": feature["id"]})
        joined = "\n".join(cap.output)
        self.assertIn(feature["id"], joined)
        self.assertIn("pipeline_step", joined)

    def test_publish_event_row_logs_debug_on_failure(self):
        feature = self.make_feature()
        self._break_durable_publish()
        row = {"step_id": "s1", "seq": 1, "iteration": 1,
               "kind": "message", "step": "lint", "payload": {},
               "created": 0.0}
        with self.assertLogs("ralphman.coordinator", level="DEBUG") as cap:
            publishing.publish_event_row(feature["id"], 7, row)
        joined = "\n".join(cap.output)
        self.assertIn(feature["id"], joined)
        self.assertIn("pipeline_event", joined)


if __name__ == "__main__":
    unittest.main()