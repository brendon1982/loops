#!/usr/bin/env python3
"""Unit tests for the shared chat rename helper (ralphman/chat_api/).

The helper is the single rename path both the auto-classifier
and the ``chat_rename`` tool go through: it renames the chat in
the store AND publishes ``chat_updated`` on the chat's own SSE channel
with the new title, so the UI can reconcile without an HTTP route.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_rename -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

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


import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.events as event_bus_module  # noqa: E402
events = ralphman.events  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from ralphman.chats.base import ChatNotFoundError  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402

# ``chat_classifier`` (the auto-rename path) publishes via the
# dual-import pattern; set the default log on both module objects.
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402


class ChatRenameTest(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        # Class-level board template + per-test copy (template mixin).
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/support/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint. The shared harness
        # (db_template.PathsTemplateMixin) builds one pre-migrated board
        # template per class; ``configure_paths()`` runs
        # ``paths.configure()`` as before and swaps in a store opened
        # over a copy of the template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # Guard: any durable publish must land in the throwaway board db,
        # never the real data/board.db (GOAL.md test-isolation rule).
        self.log = events_log.EventLog(paths.BOARD_DB_FILE)
        events_log.set_default_log(self.log)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        # Capture the configured store BEFORE the snapshot restore
        # overwrites ``paths``: the restore swaps the temp store out,
        # and an unclosed store leaks its flush timer (the
        # chat-store-flush guard fails the module otherwise).
        store = paths.chat_store
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Per-test template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def test_rename_updates_store_and_publishes_chat_updated(self):
        store = paths.get_chat_store()
        chat = store.create_chat("Old Title")
        chat_id = chat["id"]
        # Subscribe on the chat's channel BEFORE the rename so the event
        # cannot be missed.
        q = event_bus_module.bus.subscribe(chat_id)
        try:
            renamed = chat_api.rename_chat(chat_id, "New Title")
        finally:
            event_bus_module.bus.unsubscribe(chat_id, q)
        # The store carries the new title.
        self.assertEqual(store.get_chat(chat_id)["title"], "New Title")
        self.assertEqual(renamed["title"], "New Title")
        # The event was published on the chat's own channel with the
        # new title (the bus wraps payloads with chatId and type).
        self.assertFalse(q.empty())
        event = q.get_nowait()
        self.assertEqual(event["type"], "chat_updated")
        self.assertEqual(event["chatId"], chat_id)
        self.assertEqual(event["payload"]["chatId"], chat_id)
        self.assertEqual(event["payload"]["title"], "New Title")

    def test_rename_event_is_not_delivered_to_other_chats(self):
        store = paths.get_chat_store()
        chat = store.create_chat("Old Title")
        chat_id = chat["id"]
        other = store.create_chat("Other")
        other_q = event_bus_module.bus.subscribe(other["id"])
        try:
            chat_api.rename_chat(chat_id, "New Title")
        finally:
            event_bus_module.bus.unsubscribe(other["id"], other_q)
        # Only subscribers of the renamed chat's channel see the event.
        self.assertTrue(other_q.empty())

    def test_rename_also_publishes_on_the_global_chats_channel(self):
        # Regression: the list item can be renamed while the client's
        # single EventSource is attached elsewhere (no chat selected,
        # or a board channel). The rename must also reach the global
        # "chats" channel so the list updates without a re-select.
        store = paths.get_chat_store()
        chat = store.create_chat("Old Title")
        chat_id = chat["id"]
        global_q = event_bus_module.bus.subscribe(chat_api.CHATS_CHANNEL)
        try:
            chat_api.rename_chat(chat_id, "New Title")
        finally:
            event_bus_module.bus.unsubscribe(
                chat_api.CHATS_CHANNEL, global_q)
        self.assertFalse(global_q.empty())
        event = global_q.get_nowait()
        self.assertEqual(event["type"], "chat_updated")
        # The bus wrapper carries the channel name as chatId; the
        # payload itself identifies the renamed chat.
        self.assertEqual(event["payload"]["chatId"], chat_id)
        self.assertEqual(event["payload"]["title"], "New Title")

    def test_rename_unknown_chat_raises_and_publishes_nothing(self):
        q = event_bus_module.bus.subscribe("nope")
        try:
            with self.assertRaises(ChatNotFoundError):
                chat_api.rename_chat("nope", "Whatever")
        finally:
            event_bus_module.bus.unsubscribe("nope", q)
        self.assertTrue(q.empty())


if __name__ == "__main__":
    unittest.main()
