#!/usr/bin/env python3
"""Route-level tests for POST /api/chats/ask-agent.

Covers the chat-card resolution rules (first call creates chat +
link + seeded message, second call returns the same chat, a deleted
chat is replaced by a fresh one), the busy-chat enqueue path, and the
seeded message being an ordinary user message.

Shared fixtures live in ``chat_endpoints_helpers.py`` (same pattern as
``test_chat_endpoints_queued.py``).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_ask_agent -v
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Importing the helper first sets up sys.path for the ralphman modules.
# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_endpoints_helpers import (  # noqa: E402
    ChatEndpointsTest, _request, stop_and_settle)
import ask_agent_templates  # noqa: E402
import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811


class ChatAskAgentEndpointsTest(ChatEndpointsTest):

    def _start_slow_turn(self):
        """Swap in a turn that blocks until cancelled by the stop route."""
        def slow_turn(*, store, chat_id, user_text, should_cancel=None,
                      **kwargs):
            import threading
            store.add_message(chat_id, "user", user_text)
            while should_cancel is None or not should_cancel():
                time.sleep(0.02)
            raise chat_engine.TurnCancelled("cancelled")
        chat_api.chat_engine.run_chat_turn = slow_turn

    def _create_feature(self, title="Feature F"):
        return paths.get_board_store().create_feature(title)

    def _create_goal(self, title="Goal G", column="todo",
                     feature_id=None):
        feature = paths.get_board_store().create_feature(
            "Feature for %s" % title)
        return paths.get_board_store().create_card(
            title, column=column, feature_id=feature["id"])

    def _ask(self, card_id, card_kind, option, question_text=None):
        body = {"card_id": card_id, "card_kind": card_kind,
                "option": option}
        if question_text is not None:
            body["question_text"] = question_text
        return _request(self.base + "/api/chats/ask-agent", "POST", body)

    # -- happy path ----------------------------------------------------------

    def test_first_call_creates_chat_link_and_seeded_message(self):
        self._fake_turn()
        goal = self._create_goal()
        status, body = self._ask(goal["id"], "goal", "start-work")
        self.assertEqual(status, 202, body)
        chat_id = body["chat_id"]
        store = paths.get_chat_store()
        # A chat exists, titled with the card's title (the
        # auto-classifier skips it: not a default title).
        chat = store.get_chat(chat_id)
        self.assertEqual(chat["title"], goal["title"])
        from ralphman.chat_support import chat_classifier
        self.assertFalse(
            chat_classifier.is_default_title(chat["title"]))
        # The card is linked to exactly this chat.
        links = store.links_for_card(goal["id"], "goal")
        self.assertEqual([link["chat_id"] for link in links], [chat_id])
        # The seeded message is an ordinary user message: the fake
        # turn ran (seeded text + canned reply), no queue residue.
        self.assertTrue(self._wait_turn(chat_id))
        _, chat_body = _request(self.base + "/api/chats/" + chat_id)
        expected = ask_agent_templates.fill_template(
            ask_agent_templates.GOAL_OPTIONS["todo"][0]["template"],
            goal["title"], goal["id"])
        self.assertEqual([m["content"] for m in chat_body["messages"]],
                         [expected, "fake reply"])
        self.assertEqual(chat_body["queued"], [])

    def test_second_call_returns_the_same_chat(self):
        self._fake_turn()
        goal = self._create_goal()
        status, first = self._ask(goal["id"], "goal", "ask-question")
        self.assertEqual(status, 202, first)
        status, second = self._ask(goal["id"], "goal", "ask-question")
        self.assertEqual(status, 202, second)
        self.assertEqual(second["chat_id"], first["chat_id"])
        # Still exactly one link for the card.
        links = paths.get_chat_store().links_for_card(goal["id"], "goal")
        self.assertEqual(len(links), 1)

    def test_feature_uses_feature_store_and_status_options(self):
        self._fake_turn()
        feature = self._create_feature()
        status, body = self._ask(feature["id"], "feature", "start-feature")
        self.assertEqual(status, 202, body)
        chat_id = body["chat_id"]
        store = paths.get_chat_store()
        self.assertEqual(store.get_chat(chat_id)["title"], feature["title"])
        self.assertTrue(self._wait_turn(chat_id))
        _, chat_body = _request(self.base + "/api/chats/" + chat_id)
        expected = ask_agent_templates.fill_template(
            ask_agent_templates.FEATURE_OPTIONS["draft"][0]["template"],
            feature["title"], feature["id"])
        self.assertEqual([m["content"] for m in chat_body["messages"]],
                         [expected, "fake reply"])

    # -- stale link recovery ---------------------------------------------------

    def test_deleted_chat_is_replaced_and_relinked(self):
        self._fake_turn()
        goal = self._create_goal()
        status, first = self._ask(goal["id"], "goal", "ask-question")
        self.assertEqual(status, 202, first)
        # Deleting the chat removes its link (orphaned-link rule)...
        paths.get_chat_store().delete_chat(first["chat_id"])
        self.assertTrue(self._wait_turn(first["chat_id"]))
        # ...so a fresh call creates a new chat and re-links.
        status, second = self._ask(goal["id"], "goal", "ask-question")
        self.assertEqual(status, 202, second)
        self.assertNotEqual(second["chat_id"], first["chat_id"])
        links = paths.get_chat_store().links_for_card(goal["id"], "goal")
        self.assertEqual([link["chat_id"] for link in links],
                         [second["chat_id"]])

    # -- busy chat -------------------------------------------------------------

    def test_busy_chat_enqueues_seeded_message(self):
        goal = self._create_goal()
        self._start_slow_turn()
        # First call occupies the chat with the seeded message's turn.
        status, first = self._ask(goal["id"], "goal", "ask-question")
        self.assertEqual(status, 202, first)
        chat_id = first["chat_id"]
        # Second call while busy: same chat, seeded message queued.
        status, second = self._ask(goal["id"], "goal", "start-work")
        self.assertEqual(status, 202, second)
        self.assertEqual(second["chat_id"], chat_id)
        store = paths.get_chat_store()
        queued = store.list_queued(chat_id)
        self.assertEqual(len(queued), 1)
        expected = ask_agent_templates.fill_template(
            ask_agent_templates.GOAL_OPTIONS["todo"][0]["template"],
            goal["title"], goal["id"])
        self.assertEqual(queued[0]["text"], expected)
        # Finish the turn so the shared teardown sees a settled state.
        # Stopping once is not enough: the queue dispatches after EVERY
        # terminal state (deliberate design - the user queued the
        # message), so a second turn starts from the drained batch, and
        # dispatch clears the chat's stop flag at dispatch time - the
        # second turn's cancel check reads only its own cancel flag,
        # so only a later stop can cancel it. Stop-and-check until the
        # chat is fully settled (no turn running, empty queue, no
        # dispatcher in flight); the loop converges whichever
        # interleaving happens (see ``stop_and_settle`` in
        # chat_endpoints_helpers.py).
        ok = stop_and_settle(self.base, chat_id)
        self.assertTrue(ok)

    # -- the options map + question text -----------------------------------------

    def test_options_endpoint_returns_the_declarative_maps(self):
        status, body = _request(
            self.base + "/api/chats/ask-agent/options", "GET")
        self.assertEqual(status, 200, body)
        # Single source of truth: the endpoint serves the very maps the
        # endpoint fills from, for both card kinds.
        self.assertEqual(body, ask_agent_templates.OPTION_MAPS)
        self.assertEqual(sorted(body), ["feature", "goal"])
        for kind in ("goal", "feature"):
            for state, options in body[kind].items():
                self.assertTrue(options, state)
                for option in options:
                    self.assertIn("id", option)
                    self.assertIn("label", option)

    def test_question_text_is_appended_to_the_seeded_message(self):
        self._fake_turn()
        goal = self._create_goal()
        status, body = self._ask(goal["id"], "goal", "ask-question",
                                 question_text="  Why is this slow?  ")
        self.assertEqual(status, 202, body)
        chat_id = body["chat_id"]
        self.assertTrue(self._wait_turn(chat_id))
        _, chat_body = _request(self.base + "/api/chats/" + chat_id)
        expected = ask_agent_templates.fill_template(
            ask_agent_templates.GOAL_OPTIONS["todo"][-1]["template"],
            goal["title"], goal["id"]) + "\n\nWhy is this slow?"
        self.assertEqual([m["content"] for m in chat_body["messages"]],
                         [expected, "fake reply"])

    # -- error mapping ----------------------------------------------------------

    def test_unknown_card_is_404(self):
        status, body = self._ask("0" * 32, "goal", "ask-question")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_unknown_feature_is_404(self):
        status, body = self._ask("0" * 32, "feature", "ask-question")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_unknown_option_is_400(self):
        goal = self._create_goal()
        status, body = self._ask(goal["id"], "goal", "no-such-option")
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        # Nothing was created for the rejected call.
        self.assertEqual(
            paths.get_chat_store().links_for_card(goal["id"], "goal"), [])

    def test_unknown_card_kind_is_400(self):
        goal = self._create_goal()
        status, body = self._ask(goal["id"], "card", "ask-question")
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_non_string_question_text_is_400(self):
        goal = self._create_goal()
        status, body = self._ask(goal["id"], "goal", "ask-question",
                                 question_text=42)
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        self.assertEqual(
            paths.get_chat_store().links_for_card(goal["id"], "goal"), [])

    def test_missing_fields_are_400(self):
        for body in ({}, {"card_id": "", "card_kind": "goal",
                          "option": "ask-question"},
                     {"card_id": "0" * 32, "card_kind": "goal"}):
            status, resp = _request(self.base + "/api/chats/ask-agent",
                                    "POST", body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", resp)


if __name__ == "__main__":
    unittest.main()
