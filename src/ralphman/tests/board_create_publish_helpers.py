#!/usr/bin/env python3
"""Shared harness for the store-side creation-event tests.

The board store is the single publisher of ``card_created`` /
``feature_created`` events (moved out of the ``board_api`` HTTP layer
so every create path — HTTP, chat, scheduler — emits exactly one
event). These tests cover the store's publish site directly: the
durable row shape, the optional ``chatId`` key, and the fact that no
second publisher exists on the store path.

Every test base that constructs the store must set the default event
log on *every* ``events_log`` module object production code can bind
(the top-level ``events_log``, the package-qualified
``ralphman.events_log`` twin, and ``board``'s own binding) — they are
distinct module objects with separate ``_default_log`` globals.
"""

from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)

import ralphman.events  # noqa: E402
events = ralphman.events  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.events_log as events_log_pkg  # noqa: E402
events_log = ralphman.events_log  # noqa: F811

from ralphman.board import BoardStore  # noqa: E402
sys.path.insert(0, _HERE)
from db_template import BoardTemplateMixin  # noqa: E402

#: Every ``events_log`` module object the board store can bind through:
#: the top-level module and its package-qualified twin. They are
#: distinct module objects with separate ``_default_log`` globals.
_LOG_ALIASES = (events_log, events_log_pkg)


class BoardCreatePublishTest(BoardTemplateMixin, unittest.TestCase):
    """Store-side publish coverage for card/feature creation events."""

    def setUp(self):
        super().setUp()
        self.log = events_log.EventLog(self.board_path, journal_mode="OFF")
        for module in _LOG_ALIASES:
            module.set_default_log(self.log)
        # Capture the in-memory bus fan-out: the store publishes with
        # ``bus=None`` (the process-wide bus), same as the HTTP layer
        # did, so the durable row and the fan-out are one step.
        self.fan_out = []
        # ``events.bus`` is the process-wide bus *instance* (the
        # package re-exports it under the submodule's name), so the
        # patch goes on the instance's method (class-level patching is
        # impossible: a function assigned to ``bus.publish`` would
        # receive ``self`` as its first argument).
        self._orig_publish = events.bus.publish

        def _capture(channel, event_type, payload):
            self.fan_out.append((channel, event_type, payload))
            return self._orig_publish(channel, event_type, payload)

        events.bus.publish = _capture

    def tearDown(self):
        events.bus.publish = self._orig_publish
        for module in _LOG_ALIASES:
            module.set_default_log(None)
        super().tearDown()

    # -- helpers -------------------------------------------------------------

    def _rows(self):
        """Every durable board-channel row, oldest first."""
        return self.log.read_events("create-publish-test",
                                    channel="board")

    def _one_created(self, event_type):
        """The single durable row of ``event_type``, or fail."""
        rows = [row for row in self._rows()
                if row["type"] == event_type]
        self.assertEqual(len(rows), 1,
                         "expected exactly one %s row, got %d"
                         % (event_type, len(rows)))
        return rows[0]

    def _make_feature(self, **kwargs):
        return self.store.create_feature("Feature", **kwargs)

    def _make_card(self, **kwargs):
        feature_id = kwargs.pop("feature_id", None) or self._make_feature()[
            "id"]
        return self.store.create_card("Card", feature_id=feature_id,
                                      **kwargs)
