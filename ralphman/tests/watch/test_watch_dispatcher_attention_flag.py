#!/usr/bin/env python3
"""Watch dispatcher tests: the flag-aware feature-watch predicate.

A goal failure sets the feature's ``needs_attention`` flag atomically
with the card move (``board/cards.py``) but leaves ``status``
'running' — the predicate in ``evaluation.py`` must consult the flag
for the 'attention' and 'left_running' ('any') conditions, while
'complete' stays a pure status condition.

Covers:
* (a) a pending 'attention' subscription fires while the status is
  still 'running' with the flag set;
* (b) a pending 'any'/left_running subscription fires on the same
  state;
* (c) a pending 'complete' subscription does NOT fire on the flag
  alone;
* (d) no regression: the flag plus status 'attention' still fires
  the 'attention' condition;
* (e) firing stays idempotent — a second evaluation after the fire
  re-fires nothing and re-delivers nothing;
* (f) archiving a running feature fires a pending 'any'/left_running
  subscription (archiving is a move out of 'running').

Shared fixture lifecycle via ``WatchDispatcherFixtureMixin``: real
``BoardStore``/``ChatStore`` in temp dirs (never ``ralphman/data/``),
fake resume entry point, network guard installed.

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_attention_flag -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import events_log  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


class WatchDispatcherAttentionFlagTest(WatchDispatcherFixtureMixin,
                                        unittest.TestCase):

    def _messages(self, chat_id) -> int:
        return len(self.chat_store.list_messages(chat_id))

    def _flag_feature(self, feature_id: str) -> None:
        # The same write cards.py performs atomically with the failed
        # card move: the flag is set, the status stays 'running'.
        self.store.update_feature(feature_id, needs_attention=1)
        self.assertTrue(self.store.get_feature(feature_id)["needs_attention"])

    def test_attention_fires_while_status_running_and_flag_set(self):
        # Scenario (a): the flag alone (status still 'running') fires
        # a pending 'attention' subscription.
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "attention")
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             "attention")
        self._flag_feature(feature["id"])
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 1)
        sub = self.subscription(sub_id)
        self.assertEqual(sub["status"], watch_support.STATUS_FIRED)
        self.assertIsNotNone(sub["fired_at"])
        # The delivered result answers the parked watch call.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["role"], "tool")
        self.assertIn("Watch fired: feature %s" % feature["id"],
                      messages[1]["content"])
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_left_running_fires_while_status_running_and_flag_set(self):
        # Scenario (b): the 'any' alias normalises to 'left_running';
        # the flag alone fires it while the status stays 'running'.
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        sub_id = self.subscribe(chat_id, "feature", feature["id"], "any")
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             "left_running")
        self.assertEqual(
            self.subscription(sub_id)["condition"], "left_running")
        self._flag_feature(feature["id"])
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_complete_does_not_fire_on_the_flag_alone(self):
        # Scenario (c): a flagged feature is NOT complete — a pending
        # 'complete' subscription stays pending while the status is
        # 'running', even with the flag set.
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "complete")
        self._flag_feature(feature["id"])
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_PENDING)
        # Nothing was delivered (only the parked/absent messages —
        # no tool result was ever appended).
        roles = [m["role"] for m in self.chat_store.list_messages(chat_id)]
        self.assertNotIn("tool", roles)

    def test_attention_status_with_flag_still_fires(self):
        # Scenario (d): no regression — status 'attention' with the
        # flag set still fires the 'attention' condition.
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "attention")
        self._flag_feature(feature["id"])
        self.store.update_feature(feature["id"], status="attention")
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_left_running_fires_when_feature_archived(self):
        # Scenario (f): archiving is a move out of 'running' like any
        # other terminal-ish status — a pending 'left_running'
        # subscription fires when the feature is archived.
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        sub_id = self.subscribe(chat_id, "feature", feature["id"], "any")
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             "left_running")
        self.store.archive_feature(feature["id"])
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 1)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_fire_is_idempotent(self):
        # Scenario (e): firing is idempotent — a second evaluation on
        # the same flagged state re-fires nothing and re-delivers
        # nothing (the one conditional UPDATE contract).
        chat_id = self.make_chat()
        feature = self.make_feature(status="running")
        sub_id = self.subscribe(chat_id, "feature", feature["id"],
                                "attention")
        self.park_watch_call(chat_id, sub_id, "feature", feature["id"],
                             "attention")
        self._flag_feature(feature["id"])
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 1)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        delivered = self._messages(chat_id)
        # A duplicate evaluation for the already-fired subscription
        # fires nothing and appends no further messages.
        self.assertEqual(
            self.dispatcher.evaluate_feature(feature["id"]), 0)
        self.assertEqual(self.subscription(sub_id)["status"],
                         watch_support.STATUS_FIRED)
        self.assertEqual(self._messages(chat_id), delivered)


if __name__ == "__main__":
    unittest.main()
