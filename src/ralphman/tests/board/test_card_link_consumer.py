#!/usr/bin/env python3
"""Tests for the card-link consumer (board creation -> chat-card link).

Covers:

* ``card_created`` with a ``chatId`` links the chat to the card as
  kind ``"goal"`` and acks (handled);
* ``feature_created`` with a ``chatId`` links as kind ``"feature"``;
* a creation event without ``chatId`` is ignored (no link requested);
* a chat deleted before processing: the chat is verified absent and
  the row is ignored (no link);
* unrelated board events and other channels are ignored;
* ``add_link`` raising is a failure: the row is not acked and is
  retried on the next pass;
* redelivery is idempotent: a real ``ChatStore`` on a temp catalogue
  DB yields one link row after two ``add_link`` calls (the
  ``INSERT OR IGNORE`` path).

Run with:  python -m unittest ralphman.tests.board.test_card_link_consumer -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
# The tree root hosts the shared helper modules (db_template).
sys.path.insert(0, _HERE)

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
from db_template import ChatTemplateMixin  # noqa: E402
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.consumers import card_link as card_link_consumer  # noqa: E402
from ralphman.chats import ChatNotFoundError, ChatStore  # noqa: E402

class _FakeStore:
    """A chat-store stand-in: records calls, no database behind it."""

    def __init__(self, existing=("chat-1",), add_link_raises=False):
        self.existing = set(existing)
        self.add_link_raises = add_link_raises
        self.added_links = []
        self.verified_chats = []

    def get_chat(self, chat_id):
        self.verified_chats.append(chat_id)
        if chat_id not in self.existing:
            # The real store's exception (the consumer recognises it
            # across the dual-import styles by class name).
            raise ChatNotFoundError("Chat not found: %s" % chat_id)
        return {"id": chat_id, "title": "t"}

    def add_link(self, chat_id, card_id, card_kind):
        if self.add_link_raises:
            raise RuntimeError("catalogue write exploded")
        self.added_links.append((chat_id, card_id, card_kind))
        return {"chat_id": chat_id, "card_id": card_id,
                "card_kind": card_kind}





class CardLinkConsumerTest(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-card-link-")
        # The event log lives in the board database: build a migrated
        # board DB first (the board schema registers the log tables).
        board_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(board_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(board_path, journal_mode="OFF")
        self.store = _FakeStore()
        self.consumer = card_link_consumer.CardLinkConsumer(
            self.store, event_log=self.log, poll_interval=0.02)

    def tearDown(self):
        self.consumer.stop(timeout=2.0)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -------------------------------------------------------------

    def _publish_card_created(self, chat_id=None, card_id="card-1"):
        payload = {"card": {"id": card_id, "title": "Card"}}
        if chat_id is not None:
            payload["chatId"] = chat_id
        self.log.publish("board", "card_created", payload)

    def _publish_feature_created(self, chat_id=None, feature_id="feat-1"):
        payload = {"feature": {"id": feature_id, "title": "Flow"}}
        if chat_id is not None:
            payload["chatId"] = chat_id
        self.log.publish("board", "feature_created", payload)

    # -- the happy paths -------------------------------------------------------

    def test_card_created_with_chat_id_links_as_goal_and_handles(self):
        self._publish_card_created(chat_id="chat-1", card_id="card-9")
        self.assertEqual(self.consumer.consume_once(), 1)
        self.assertEqual(self.store.added_links,
                         [("chat-1", "card-9", "goal")])
        self.assertEqual(self.store.verified_chats, ["chat-1"])
        self.assertEqual(self.log.get_cursor(card_link_consumer.CONSUMER_NAME),
                         self.log.latest_seq())

    def test_feature_created_with_chat_id_links_as_feature(self):
        self._publish_feature_created(chat_id="chat-1", feature_id="feat-9")
        self.assertEqual(self.consumer.consume_once(), 1)
        self.assertEqual(self.store.added_links,
                         [("chat-1", "feat-9", "feature")])

    # -- the ignored paths -----------------------------------------------------

    def test_created_event_without_chat_id_is_ignored(self):
        self._publish_card_created()
        self.assertEqual(self.consumer.consume_once(), 1)
        self.assertEqual(self.store.added_links, [])
        self.assertEqual(self.log.dead_letters(), [])

    def test_deleted_chat_is_verified_absent_and_ignored(self):
        # The chat no longer exists in the store: the row is skipped,
        # not failed — the delete pass already swept its links.
        self._publish_card_created(chat_id="chat-deleted", card_id="card-3")
        self.assertEqual(self.consumer.consume_once(), 1)
        self.assertEqual(self.store.verified_chats, ["chat-deleted"])
        self.assertEqual(self.store.added_links, [])
        self.assertEqual(self.log.dead_letters(), [])

    def test_unrelated_rows_are_ignored(self):
        self.log.publish("board", "card_updated", {"card": {"id": "card-1"}})
        self.log.publish("board", "card_moved",
                         {"card": {"id": "card-1"}, "to": "done"})
        self.log.publish("chat", "chat.classify", {"chatId": "chat-1"})
        self.log.publish("board", "card_created",
                         {"card": {"id": "card-2"}})  # no chatId
        self.assertEqual(self.consumer.consume_once(), 4)
        self.assertEqual(self.store.added_links, [])
        self.assertEqual(self.log.dead_letters(), [])

    # -- the failure paths -----------------------------------------------------

    def test_add_link_raising_is_failed_and_retried(self):
        store = _FakeStore(add_link_raises=True)
        consumer = card_link_consumer.CardLinkConsumer(
            store, event_log=self.log, poll_interval=0.02)
        self.addCleanup(consumer.stop)
        self._publish_card_created(chat_id="chat-1")
        self.assertEqual(consumer.consume_once(), 0)  # nothing acked
        self.assertEqual(self.log.get_cursor(card_link_consumer.CONSUMER_NAME),
                         0)
        # The store recovers: the next pass re-reads the row and links.
        store.add_link_raises = False
        self.assertEqual(consumer.consume_once(), 1)
        self.assertEqual(store.added_links, [("chat-1", "card-1", "goal")])

    # -- idempotency against the real store -------------------------------------


class CardLinkRedeliveryTest(ChatTemplateMixin, unittest.TestCase):
    """Idempotency against a real ChatStore over a templated catalogue."""

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-card-link-log-")
        # The event log lives in the board database: build a migrated
        # board DB for the log template.
        board_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(board_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(board_path, journal_mode="OFF")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def _publish_card_created(self, chat_id=None, card_id="card-1"):
        payload = {"card": {"id": card_id, "title": "Card"}}
        if chat_id is not None:
            payload["chatId"] = chat_id
        self.log.publish("board", "card_created", payload)

    def _link_rows(self, store):
        with store._catalogue() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT chat_id, card_id, card_kind FROM chat_card_links"
            ).fetchall()
        return [(r["chat_id"], r["card_id"], r["card_kind"]) for r in rows]

    def test_redelivery_yields_one_link_row(self):
        # A crash before ack re-reads the same event: add_link is
        # INSERT OR IGNORE over UNIQUE (chat_id, card_id, card_kind),
        # so two deliveries persist exactly one link.
        chat_store = self.store
        chat_id = chat_store.create_chat("Linked chat")["id"]
        consumer = card_link_consumer.CardLinkConsumer(
            chat_store, event_log=self.log, poll_interval=0.02)
        self.addCleanup(consumer.stop)
        self._publish_card_created(chat_id=chat_id, card_id="card-1")
        # First delivery: handled.
        self.assertEqual(consumer.consume_once(), 1)
        # Replay the same event (read from seq 0, ignoring the cursor).
        rows = self.log.read_events(card_link_consumer.CONSUMER_NAME,
                                    after_seq=0)
        from ralphman.consumers import consume_rows
        acked = consume_rows(self.log, card_link_consumer.CONSUMER_NAME,
                             rows, consumer._handle_event)  # noqa: SLF001
        self.assertEqual(acked, 1)
        self.assertEqual(self._link_rows(chat_store),
                         [(chat_id, "card-1", "goal")])
        linked = chat_store.cards_for_chat(chat_id)
        self.assertEqual(len(linked), 1)
        self.assertEqual((linked[0]["chat_id"], linked[0]["card_id"],
                          linked[0]["card_kind"]),
                         (chat_id, "card-1", "goal"))


if __name__ == "__main__":
    unittest.main()
