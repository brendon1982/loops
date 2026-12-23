#!/usr/bin/env python3
"""Store-level tests for the chat archive operations
(``ralphman/chats/archive_ops.py``): archive/unarchive, the archived
listing (ordering, paging, title filter), and the live-list contract
(archived chats excluded, ``get_chat`` exposing the flag).

Follows the shared chat-store test conventions: the DB-template harness
(one pre-migrated catalogue per class, one copy per test) and the
per-module network/chat-store-flush guards.

Run with:  python -m unittest ralphman.tests.test_chat_archive -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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


from chats_helpers import (  # noqa: E402
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
    inspect_connect,
)


class ChatArchiveTest(ChatTemplateMixin, unittest.TestCase):
    # setUp/tearDown come from the shared template harness
    # (db_template.py): ``self.catalogue`` is the copied catalogue path
    # and ``self.store`` the opened store (closed on teardown).

    def _create(self, title: str) -> dict:
        return self.store.create_chat(title)

    def _set_updated(self, chat_id: str, value: float) -> None:
        """Pin a chat's ``updated`` so ordering tests are deterministic."""
        with self.store._catalogue() as conn:
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?",
                         (value, chat_id))

    # -- archive / unarchive ---------------------------------------------------

    def test_archive_removes_chat_from_the_live_list(self):
        """Archiving hides the chat from list_chats and sets the flag."""
        a = self._create("Live")
        b = self._create("Doomed")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"], b["id"]])
        updated = self.store.archive_chat(b["id"])
        self.assertEqual(updated["id"], b["id"])
        self.assertEqual(updated["archived"], 1)
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"]])
        # The archived record keeps its position: archiving hides, it
        # does not reorder or delete.
        self.assertEqual(updated["position"], b["position"])

    def test_unarchive_restores_the_chat_to_the_live_list(self):
        """Unarchiving clears the flag and the chat reappears live."""
        a = self._create("A")
        b = self._create("B")
        self.store.archive_chat(b["id"])
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"]])
        updated = self.store.unarchive_chat(b["id"])
        self.assertEqual(updated["archived"], 0)
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"], b["id"]])

    def test_archive_and_unarchive_are_idempotent(self):
        """Re-archiving or re-unarchiving succeeds without error."""
        chat = self._create("A")
        self.store.archive_chat(chat["id"])
        again = self.store.archive_chat(chat["id"])
        self.assertEqual(again["archived"], 1)
        self.store.unarchive_chat(chat["id"])
        again = self.store.unarchive_chat(chat["id"])
        self.assertEqual(again["archived"], 0)

    def test_archive_unknown_chat_raises(self):
        """Archiving a missing chat raises ChatNotFoundError."""
        with self.assertRaises(ChatNotFoundError):
            self.store.archive_chat("nope")
        with self.assertRaises(ChatNotFoundError):
            self.store.unarchive_chat("nope")

    def test_get_chat_exposes_the_archived_flag(self):
        """``get_chat`` carries the flag; it defaults to not archived."""
        chat = self._create("A")
        self.assertEqual(self.store.get_chat(chat["id"])["archived"], 0)
        self.store.archive_chat(chat["id"])
        self.assertEqual(self.store.get_chat(chat["id"])["archived"], 1)

    def test_archive_survives_reopen(self):
        """The flag is durable: a fresh store on the catalogue sees it."""
        chat = self._create("A")
        self.store.archive_chat(chat["id"])
        reopened = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            self.assertEqual([c["id"] for c in reopened.list_chats()], [])
            self.assertEqual(reopened.get_chat(chat["id"])["archived"], 1)
            self.assertEqual([c["id"] for c in reopened.list_archived_chats(10)],
                             [chat["id"]])
        finally:
            reopened.close()

    # -- archived listing: ordering, paging, filter ----------------------------

    def test_archived_list_orders_by_updated_desc(self):
        """The archived list is ordered most-recently-updated first."""
        old = self._create("Old")
        new = self._create("New")
        mid = self._create("Mid")
        for chat in (old, mid, new):
            self.store.archive_chat(chat["id"])
        # archive_chat rewrites ``updated``, so pin distinct timestamps.
        self._set_updated(old["id"], 100.0)
        self._set_updated(mid["id"], 300.0)
        self._set_updated(new["id"], 200.0)
        rows = self.store.list_archived_chats(10)
        self.assertEqual([r["id"] for r in rows],
                         [mid["id"], new["id"], old["id"]])

    def test_archived_list_ties_break_by_id_desc(self):
        """Equal ``updated`` timestamps order by id descending."""
        a = self._create("A")
        b = self._create("B")
        for chat in (a, b):
            self.store.archive_chat(chat["id"])
            self._set_updated(chat["id"], 100.0)
        rows = self.store.list_archived_chats(10)
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([a["id"], b["id"]]))
        self.assertEqual([r["id"] for r in rows],
                         sorted([a["id"], b["id"]], reverse=True))

    def test_archived_list_rows_match_list_chats_shape(self):
        """Each archived row carries the same keys as a live row."""
        chat = self._create("A")
        live_keys = set(self.store.list_chats()[0])
        self.store.archive_chat(chat["id"])
        row = self.store.list_archived_chats(10)[0]
        self.assertEqual(set(row), live_keys)

    def test_archived_list_excludes_unarchived_chats(self):
        """The archived list never shows a live chat."""
        live = self._create("Live")
        archived = self._create("Archived")
        self.store.archive_chat(archived["id"])
        rows = self.store.list_archived_chats(10)
        self.assertEqual([r["id"] for r in rows], [archived["id"]])
        self.assertNotIn(live["id"], [r["id"] for r in rows])

    def test_paging_returns_disjoint_consecutive_pages(self):
        """LIMIT/OFFSET pages tile the list without overlap or gaps."""
        ids = [self._create("Chat %d" % i)["id"] for i in range(5)]
        for chat_id in ids:
            self.store.archive_chat(chat_id)
        # Pin descending updated order so the full order is deterministic.
        for index, chat_id in enumerate(ids):
            self._set_updated(chat_id, float(100 - index))
        expected = ids  # most recently updated first == creation order
        page1 = self.store.list_archived_chats(2, 0)
        page2 = self.store.list_archived_chats(2, 2)
        page3 = self.store.list_archived_chats(2, 4)
        self.assertEqual([r["id"] for r in page1], expected[:2])
        self.assertEqual([r["id"] for r in page2], expected[2:4])
        self.assertEqual([r["id"] for r in page3], expected[4:])
        seen = [r["id"] for r in page1 + page2 + page3]
        self.assertEqual(len(seen), len(set(seen)))

    def test_title_filter_is_case_insensitive_substring(self):
        """The filter matches case-insensitive substrings before paging."""
        keep = self._create("Weekly Report")
        also = self._create("my REPORTS")
        self._create("Unrelated")
        for chat in (keep, also):
            self.store.archive_chat(chat["id"])
        rows = self.store.list_archived_chats(10, title_filter="report")
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([keep["id"], also["id"]]))
        rows = self.store.list_archived_chats(10, title_filter="REPORT")
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([keep["id"], also["id"]]))

    def test_title_filter_escapes_like_wildcards(self):
        """``%`` and ``_`` in the filter match literally, not as wildcards."""
        literal = self._create("100% done")
        underscore = self._create("snake_case")
        wildcard_bait = self._create("100Xdone")
        for chat in (literal, underscore, wildcard_bait):
            self.store.archive_chat(chat["id"])
        rows = self.store.list_archived_chats(10, title_filter="100%")
        self.assertEqual([r["id"] for r in rows], [literal["id"]])
        rows = self.store.list_archived_chats(10, title_filter="snake_case")
        self.assertEqual([r["id"] for r in rows], [underscore["id"]])

    def test_filter_applies_before_paging(self):
        """The filter runs before LIMIT/OFFSET (page 2 of filtered set)."""
        first = self._create("Alpha task")
        second = self._create("Beta task")
        third = self._create("Gamma task")
        for chat in (first, second, third):
            self.store.archive_chat(chat["id"])
        # updated order: gamma (newest) > beta > alpha.
        self._set_updated(third["id"], 300.0)
        self._set_updated(second["id"], 200.0)
        self._set_updated(first["id"], 100.0)
        page = self.store.list_archived_chats(1, 1, title_filter="task")
        self.assertEqual([r["id"] for r in page], [second["id"]])

    def test_list_archived_validates_paging_arguments(self):
        """Negative or non-int limit/offset raise ValueError."""
        chat = self._create("A")
        self.store.archive_chat(chat["id"])
        for bad_call in (
            lambda: self.store.list_archived_chats(-1),
            lambda: self.store.list_archived_chats(0, -1),
            lambda: self.store.list_archived_chats(2.5),
            lambda: self.store.list_archived_chats("5"),
            lambda: self.store.list_archived_chats(True),
        ):
            with self.assertRaises(ValueError):
                bad_call()

    def test_archived_chats_excluded_from_live_list_with_positions_intact(
            self):
        """Archiving a middle chat leaves neighbours' positions untouched."""
        a = self._create("A")
        b = self._create("B")
        c = self._create("C")
        self.store.archive_chat(b["id"])
        remaining = self.store.list_chats()
        self.assertEqual([r["id"] for r in remaining], [a["id"], c["id"]])
        self.assertEqual([r["position"] for r in remaining],
                         [a["position"], c["position"]])


class ChatArchiveRawColumnTest(unittest.TestCase):
    """Direct-column checks that bypass the store's API layer."""

    def setUp(self):
        import tempfile
        import shutil
        self.tmpdir = tempfile.mkdtemp(prefix="test-chat-archive-")
        self.catalogue = os.path.join(self.tmpdir, "chats.db")
        self.store = ChatStore(self.catalogue, journal_mode="OFF")

    def tearDown(self):
        self.store.close()
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_default_column_value_is_zero(self):
        """Every freshly created chat row has archived = 0 in the DB."""
        chat = self.store.create_chat("A")
        conn = inspect_connect(self.catalogue)
        try:
            row = conn.execute(
                "SELECT archived FROM chats WHERE id = ?",
                (chat["id"],)).fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], 0)


if __name__ == "__main__":
    unittest.main()
