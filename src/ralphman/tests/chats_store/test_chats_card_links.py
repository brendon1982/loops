#!/usr/bin/env python3
"""Card-link tests for the chat storage abstraction (ralphman/chats/
card_links.py and the ``chat_card_links`` catalogue migration):
adding links, lookup ordering, uniqueness, delete cleanup, and
durability across close/reopen.

Shared fixtures live in ``chats_helpers.py`` / ``db_template.py``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_card_links -v
"""

import os
import sys
import unittest

# Per-module guards (network + chat-store flush), installed below.
# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from ralphman.tests.chats_helpers import ChatTemplateMixin


class ChatCardLinksTest(ChatTemplateMixin, unittest.TestCase):
    # setUp/tearDown come from the shared template harness
    # (db_template.py): one pre-migrated catalogue per class, one copy
    # per test, ``journal_mode="OFF"`` seam. ``self.catalogue`` is the
    # copied catalogue path and ``self.store`` the opened store.

    # -- add_link ----------------------------------------------------------

    def test_add_link_stores_record(self):
        chat = self.store.create_chat("A")
        link = self.store.add_link(chat["id"], "goal-a", "goal")
        self.assertEqual(link["chat_id"], chat["id"])
        self.assertEqual(link["card_id"], "goal-a")
        self.assertEqual(link["card_kind"], "goal")
        self.assertIsInstance(link["created"], float)
        self.assertTrue(link["id"])

    def test_add_link_is_idempotent(self):
        # UNIQUE(chat_id, card_id, card_kind) + INSERT OR IGNORE: a
        # duplicate add returns the existing row, no second row.
        chat = self.store.create_chat("A")
        first = self.store.add_link(chat["id"], "goal-a", "goal")
        second = self.store.add_link(chat["id"], "goal-a", "goal")
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["chat_id"], first["chat_id"])
        self.assertEqual(self.store.links_for_card("goal-a", "goal"),
                         [first])

    def test_unique_is_scoped_per_card_and_kind(self):
        # The same card id with a different kind, or a different card
        # id, is a distinct link.
        chat = self.store.create_chat("A")
        goal = self.store.add_link(chat["id"], "card-1", "goal")
        feature = self.store.add_link(chat["id"], "card-1", "feature")
        other = self.store.add_link(chat["id"], "card-2", "goal")
        self.assertNotEqual(goal["id"], feature["id"])
        self.assertNotEqual(goal["id"], other["id"])
        self.assertEqual(len(self.store.cards_for_chat(chat["id"])), 3)

    # -- links_for_card ------------------------------------------------------

    def test_links_for_card_unknown_card_is_empty(self):
        self.assertEqual(self.store.links_for_card("nope", "goal"), [])

    def test_links_for_card_orders_by_created(self):
        # Earliest first: "the" chat for a card is the first row.
        first = self.store.create_chat("First")
        second = self.store.create_chat("Second")
        third = self.store.create_chat("Third")
        self.store.add_link(third["id"], "goal-a", "goal")
        self.store.add_link(first["id"], "goal-a", "goal")
        self.store.add_link(second["id"], "goal-a", "goal")
        links = self.store.links_for_card("goal-a", "goal")
        self.assertEqual([lnk["chat_id"] for lnk in links],
                         [third["id"], first["id"], second["id"]])

    def test_links_for_card_ignores_other_kind(self):
        chat = self.store.create_chat("A")
        goal_link = self.store.add_link(chat["id"], "card-1", "goal")
        self.store.add_link(chat["id"], "card-1", "feature")
        links = self.store.links_for_card("card-1", "goal")
        self.assertEqual([lnk["id"] for lnk in links], [goal_link["id"]])

    def test_many_to_many_across_chats(self):
        # One card linked to several chats; one chat linked to cards.
        a = self.store.create_chat("A")
        b = self.store.create_chat("B")
        self.store.add_link(a["id"], "goal-a", "goal")
        self.store.add_link(b["id"], "goal-a", "goal")
        self.store.add_link(b["id"], "goal-b", "goal")
        self.assertEqual(len(self.store.links_for_card("goal-a", "goal")), 2)
        self.assertEqual(len(self.store.cards_for_chat(b["id"])), 2)

    # -- cards_for_chat ------------------------------------------------------

    def test_cards_for_chat_returns_both_kinds(self):
        chat = self.store.create_chat("A")
        goal = self.store.add_link(chat["id"], "goal-a", "goal")
        feature = self.store.add_link(chat["id"], "feature-1", "feature")
        cards = self.store.cards_for_chat(chat["id"])
        self.assertEqual({c["id"] for c in cards},
                         {goal["id"], feature["id"]})
        kinds = {c["card_id"]: c["card_kind"] for c in cards}
        self.assertEqual(kinds, {"goal-a": "goal",
                                 "feature-1": "feature"})

    def test_cards_for_chat_unknown_chat_is_empty(self):
        self.assertEqual(self.store.cards_for_chat("nope"), [])

    def test_cards_for_chat_orders_by_created(self):
        chat = self.store.create_chat("A")
        first = self.store.add_link(chat["id"], "goal-a", "goal")
        second = self.store.add_link(chat["id"], "feature-1", "feature")
        cards = self.store.cards_for_chat(chat["id"])
        self.assertEqual([c["id"] for c in cards],
                         [first["id"], second["id"]])

    # -- delete cleanup ------------------------------------------------------

    def test_delete_chat_removes_its_links(self):
        chat = self.store.create_chat("A")
        other = self.store.create_chat("B")
        self.store.add_link(chat["id"], "goal-a", "goal")
        self.store.add_link(chat["id"], "feature-1", "feature")
        self.store.add_link(other["id"], "goal-a", "goal")
        self.store.delete_chat(chat["id"])
        # The deleted chat's links are gone; the surviving chat keeps
        # its own link to the same card.
        links = self.store.links_for_card("goal-a", "goal")
        self.assertEqual([lnk["chat_id"] for lnk in links], [other["id"]])
        self.assertEqual(self.store.cards_for_chat(chat["id"]), [])

    def test_links_for_card_misses_after_chat_deleted(self):
        # Orphaned-link rule: a link whose chat is gone simply does not
        # exist — the lookup for the last chat of a card misses (empty
        # list), which callers treat as "create a fresh chat".
        chat = self.store.create_chat("A")
        self.store.add_link(chat["id"], "goal-a", "goal")
        self.store.delete_chat(chat["id"])
        self.assertEqual(self.store.links_for_card("goal-a", "goal"), [])

    def test_relink_after_delete_creates_fresh_link(self):
        # After deletion, adding a new link for the same card works and
        # returns a fresh row (the old unique key is free again).
        chat = self.store.create_chat("A")
        old = self.store.add_link(chat["id"], "goal-a", "goal")
        self.store.delete_chat(chat["id"])
        fresh = self.store.create_chat("B")
        new = self.store.add_link(fresh["id"], "goal-a", "goal")
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(self.store.links_for_card("goal-a", "goal"),
                         [new])

    # -- durability ----------------------------------------------------------

    def test_links_survive_close_and_reopen(self):
        chat = self.store.create_chat("A")
        link = self.store.add_link(chat["id"], "goal-a", "goal")
        reopened = self.open_store()
        self.store.close()
        try:
            links = reopened.links_for_card("goal-a", "goal")
            self.assertEqual([lnk["id"] for lnk in links], [link["id"]])
            self.assertEqual(
                [c["chat_id"] for c in reopened.cards_for_chat(chat["id"])],
                [chat["id"]])
        finally:
            reopened.close()

    def test_links_survive_new_store_instance(self):
        # The catalogue is the durable home: a second store over the
        # same catalogue file resolves the links.
        chat = self.store.create_chat("A")
        self.store.add_link(chat["id"], "goal-a", "goal")
        other = self.open_store()
        self.store.close()
        try:
            self.assertEqual(len(other.links_for_card("goal-a", "goal")), 1)
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
