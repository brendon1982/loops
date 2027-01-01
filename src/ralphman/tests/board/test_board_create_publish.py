#!/usr/bin/env python3
"""Store-side creation-event publish tests for the board package.

The board store is the single publisher of ``card_created`` /
``feature_created`` events. Coverage:

* ``create_card`` / ``create_feature`` with ``chat_id`` publish one
  durable row whose payload carries ``chatId`` plus the full record;
* without ``chat_id`` the payload has no ``chatId`` key;
* the in-memory bus fan-out happens exactly once per create (the
  durable row and the fan-out are one step, no second fan-out);
* the published payload still decodes under the event contract
  (the extra ``chatId`` key is compatible with the decoder);
* the watch dispatcher's consumer module accepts the payload shape.

Run with:  python -m unittest ralphman.tests.board.test_board_create_publish -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from board_create_publish_helpers import (  # noqa: F401,E402
    BoardCreatePublishTest,
)

import ralphman.events  # noqa: E402
events = ralphman.events  # noqa: F811
from ralphman.events_log import contract  # noqa: E402
from ralphman.watch_dispatcher.core import (  # noqa: E402
    HANDLED,
    WatchDispatcher,
)


class CardCreatedPublishTest(BoardCreatePublishTest):

    def test_create_card_with_chat_id_publishes_payload_with_chat_id(self):
        card = self._make_card(chat_id="chat-42")
        row = self._one_created("card_created")
        self.assertEqual(row["channel"], "board")
        payload = row["payload"]
        self.assertEqual(payload["type"], "card_created")
        self.assertEqual(payload["chatId"], "chat-42")
        self.assertEqual(payload["card"]["id"], card["id"])
        self.assertEqual(payload["card"]["title"], "Card")

    def test_create_card_without_chat_id_publishes_without_chat_id_key(self):
        self._make_card()
        payload = self._one_created("card_created")["payload"]
        self.assertEqual(payload["type"], "card_created")
        self.assertNotIn("chatId", payload)
        self.assertIn("id", payload["card"])

    def test_create_card_fans_out_on_the_bus_exactly_once(self):
        # The helper's card creation also creates its parent feature
        # (a separate board event); count only the card's fan-out.
        self._make_card(chat_id="chat-7")
        board_frames = [frame for frame in self.fan_out
                        if frame[0] == "board"
                        and frame[1] == "card_created"]
        self.assertEqual(len(board_frames), 1)
        channel, event_type, payload = board_frames[0]
        self.assertEqual(event_type, "card_created")
        self.assertEqual(payload["chatId"], "chat-7")

    def test_created_card_payload_decodes_under_the_contract(self):
        # The extra chatId key is compatible: the decoder only
        # requires the card record with an id.
        self._make_card(chat_id="chat-1")
        contract.decode_event(self._one_created("card_created"))


class FeatureCreatedPublishTest(BoardCreatePublishTest):

    def test_create_feature_with_chat_id_publishes_payload_with_chat_id(self):
        feature = self.store.create_feature("Flow", chat_id="chat-42")
        row = self._one_created("feature_created")
        self.assertEqual(row["channel"], "board")
        payload = row["payload"]
        self.assertEqual(payload["type"], "feature_created")
        self.assertEqual(payload["chatId"], "chat-42")
        self.assertEqual(payload["feature"]["id"], feature["id"])

    def test_create_feature_without_chat_id_publishes_without_chat_id_key(self):
        self.store.create_feature("Flow")
        payload = self._one_created("feature_created")["payload"]
        self.assertEqual(payload["type"], "feature_created")
        self.assertNotIn("chatId", payload)
        self.assertIn("id", payload["feature"])

    def test_create_feature_fans_out_on_the_bus_exactly_once(self):
        self.store.create_feature("Flow")
        board_frames = [frame for frame in self.fan_out
                        if frame[0] == "board"]
        self.assertEqual(len(board_frames), 1)
        self.assertEqual(board_frames[0][1], "feature_created")

    def test_created_feature_payload_decodes_under_the_contract(self):
        self.store.create_feature("Flow", chat_id="chat-1")
        contract.decode_event(self._one_created("feature_created"))


class CreatePublishDegradesQuietlyTest(BoardCreatePublishTest):
    """A broken events module must not break card/feature creation."""

    def test_create_card_survives_a_broken_events_publish(self):
        from ralphman.events_log import default as default_module
        def _broken(*args, **kwargs):
            raise RuntimeError("events module is broken")

        # The mixin modules bind ``publish_created`` at import time;
        # replace it with the helper's own failure mode by routing
        # every log alias at a log whose publish raises.
        original_get = default_module.get_default_log
        default_module.get_default_log = _broken
        self.addCleanup(setattr, default_module, "get_default_log",
                        original_get)
        card = self._make_card(chat_id="chat-1")
        self.assertTrue(card["id"])
        feature = self.store.create_feature("Flow", chat_id="chat-1")
        self.assertTrue(feature["id"])
        self.assertEqual(self._rows(), [])


class WatchDispatcherIgnoresChatIdKeyTest(BoardCreatePublishTest):
    """The dispatcher must not choke on a payload with extra ``chatId``.

    The store now stamps ``chatId`` onto creation payloads; the
    dispatcher decodes them through the contract (which only requires
    the record with an id) and treats them as recognized card/feature
    events.
    """

    def _dispatcher(self):
        # No pending subscriptions: evaluation runs but fires nothing;
        # the evaluated ids are recorded through the mixin's own hooks.
        dispatcher = WatchDispatcher(board_store=self.store,
                                     chat_store=None,
                                     event_log=self.log,
                                     turn_manager=object())
        evaluated_cards = []
        evaluated_features = []
        dispatcher.evaluate_goal = evaluated_cards.append
        dispatcher.evaluate_feature = evaluated_features.append
        return dispatcher, evaluated_cards, evaluated_features

    def test_card_created_with_chat_id_is_a_recognized_card_event(self):
        card = self._make_card(chat_id="chat-9")
        row = self._one_created("card_created")
        dispatcher, cards, _features = self._dispatcher()
        self.assertEqual(
            dispatcher._evaluate_event(row), HANDLED,
            "card_created with chatId must evaluate, not fail")
        self.assertEqual(cards, [card["id"]])
        self.assertEqual(dispatcher._last_processed_seq, row["seq"])

    def test_feature_created_with_chat_id_is_a_recognized_feature_event(self):
        feature = self.store.create_feature("Flow", chat_id="chat-9")
        row = self._one_created("feature_created")
        dispatcher, _cards, features = self._dispatcher()
        self.assertEqual(dispatcher._evaluate_event(row), HANDLED,
                         "feature_created with chatId must evaluate, "
                         "not fail")
        self.assertEqual(features, [feature["id"]])
        self.assertEqual(dispatcher._last_processed_seq, row["seq"])


if __name__ == "__main__":
    unittest.main()
