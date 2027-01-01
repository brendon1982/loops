#!/usr/bin/env python3
"""Store-level tests for the chat status operations
(``ralphman/chats/status_ops.py``): ``set_status`` transitions and
validation, the per-status paged listing (ordering, paging, title
filter), the archived wrapper, and the live-list contract (non-live
chats excluded, ``get_chat`` exposing the status).

Follows the shared chat-store test conventions: the DB-template harness
(one pre-migrated catalogue per class, one copy per test) and the
per-module network/chat-store-flush guards.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_status -v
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


from ralphman.tests.chats_helpers import (
    CHAT_STATUSES,
    ChatNotFoundError,
    ChatStore,
    ChatTemplateMixin,
    inspect_connect,
)


class ChatStatusTest(ChatTemplateMixin, unittest.TestCase):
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

    # -- set_status ------------------------------------------------------------

    def test_set_status_hides_the_chat_from_the_live_list(self):
        """A non-live chat vanishes from list_chats."""
        a = self._create("Live")
        b = self._create("Doomed")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"], b["id"]])
        updated = self.store.set_status(b["id"], "archived")
        self.assertEqual(updated["id"], b["id"])
        self.assertEqual(updated["status"], "archived")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"]])
        # The non-live record keeps its position: a status change hides
        # it, it never deletes it.
        self.assertEqual(updated["position"], b["position"])

    def test_do_later_is_a_full_status(self):
        """``do_later`` chats leave the live list and join their listing."""
        a = self._create("A")
        b = self._create("B")
        self.store.set_status(b["id"], "do_later")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"]])
        rows = self.store.list_chats_by_status("do_later", 10)
        self.assertEqual([r["id"] for r in rows], [b["id"]])

    def test_set_status_restores_a_chat_to_the_live_list(self):
        """Setting a non-live chat back to live re-adds it."""
        a = self._create("A")
        b = self._create("B")
        self.store.set_status(b["id"], "archived")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"]])
        updated = self.store.set_status(b["id"], "live")
        self.assertEqual(updated["status"], "live")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [a["id"], b["id"]])

    def test_set_status_is_idempotent(self):
        """Setting a status a chat already has succeeds without error."""
        chat = self._create("A")
        self.store.set_status(chat["id"], "archived")
        again = self.store.set_status(chat["id"], "archived")
        self.assertEqual(again["status"], "archived")
        self.store.set_status(chat["id"], "live")
        again = self.store.set_status(chat["id"], "live")
        self.assertEqual(again["status"], "live")

    def test_set_status_unknown_status_raises(self):
        """The enum rejects a status outside CHAT_STATUSES."""
        chat = self._create("A")
        for bad in ("Live", "", "deleted", "pending", None):
            with self.subTest(status=bad), self.assertRaises(ValueError):
                self.store.set_status(chat["id"], bad)
        # A rejected status never touched the row.
        self.assertEqual(self.store.get_chat(chat["id"])["status"], "live")

    def test_set_status_unknown_chat_raises(self):
        """Setting a missing chat's status raises ChatNotFoundError."""
        with self.assertRaises(ChatNotFoundError):
            self.store.set_status("nope", "archived")
        with self.assertRaises(ChatNotFoundError):
            self.store.set_status("nope", "live")

    def test_get_chat_exposes_the_status(self):
        """``get_chat`` carries the status; it defaults to live."""
        chat = self._create("A")
        self.assertEqual(self.store.get_chat(chat["id"])["status"], "live")
        self.store.set_status(chat["id"], "do_later")
        self.assertEqual(self.store.get_chat(chat["id"])["status"],
                         "do_later")

    def test_status_survives_reopen(self):
        """The status is durable: a fresh store on the catalogue sees it."""
        chat = self._create("A")
        self.store.set_status(chat["id"], "archived")
        reopened = ChatStore(self.catalogue, journal_mode="OFF")
        try:
            self.assertEqual([c["id"] for c in reopened.list_chats()], [])
            self.assertEqual(reopened.get_chat(chat["id"])["status"],
                             "archived")
            self.assertEqual([c["id"] for c in reopened.list_archived_chats(10)],
                             [chat["id"]])
        finally:
            reopened.close()

    def test_status_change_leaves_neighbours_positions_untouched(self):
        """Setting a middle chat non-live leaves neighbours' positions untouched."""
        a = self._create("A")
        b = self._create("B")
        c = self._create("C")
        self.store.set_status(b["id"], "archived")
        remaining = self.store.list_chats()
        self.assertEqual([r["id"] for r in remaining], [a["id"], c["id"]])
        self.assertEqual([r["position"] for r in remaining],
                         [a["position"], c["position"]])

    # -- list_chats_by_status --------------------------------------------------

    def test_status_list_is_ordered_most_recently_updated_first(self):
        """The listing orders most-recently-updated first."""
        old = self._create("Old")
        new = self._create("New")
        mid = self._create("Mid")
        for chat in (old, mid, new):
            self.store.set_status(chat["id"], "archived")
        # set_status rewrites ``updated``, so pin distinct timestamps.
        self._set_updated(old["id"], 100.0)
        self._set_updated(mid["id"], 300.0)
        self._set_updated(new["id"], 200.0)
        rows = self.store.list_chats_by_status("archived", 10)
        self.assertEqual([r["id"] for r in rows],
                         [mid["id"], new["id"], old["id"]])

    def test_status_list_ties_break_by_id_desc(self):
        """Equal ``updated`` timestamps order by id descending."""
        a = self._create("A")
        b = self._create("B")
        for chat in (a, b):
            self.store.set_status(chat["id"], "do_later")
            self._set_updated(chat["id"], 100.0)
        rows = self.store.list_chats_by_status("do_later", 10)
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([a["id"], b["id"]]))
        self.assertEqual([r["id"] for r in rows],
                         sorted([a["id"], b["id"]], reverse=True))

    def test_status_list_rows_match_list_chats_shape(self):
        """Each listed row carries the same keys as a live row."""
        chat = self._create("A")
        live_keys = set(self.store.list_chats()[0])
        self.store.set_status(chat["id"], "archived")
        row = self.store.list_chats_by_status("archived", 10)[0]
        self.assertEqual(set(row), live_keys)

    def test_status_list_excludes_other_statuses(self):
        """A status listing never shows a chat with a different status."""
        live = self._create("Live")
        later = self._create("Later")
        archived = self._create("Archived")
        self.store.set_status(later["id"], "do_later")
        self.store.set_status(archived["id"], "archived")
        rows = self.store.list_chats_by_status("archived", 10)
        self.assertEqual([r["id"] for r in rows], [archived["id"]])
        self.assertNotIn(live["id"], [r["id"] for r in rows])
        self.assertNotIn(later["id"], [r["id"] for r in rows])
        rows = self.store.list_chats_by_status("do_later", 10)
        self.assertEqual([r["id"] for r in rows], [later["id"]])

    def test_status_list_paging_returns_disjoint_consecutive_pages(self):
        """LIMIT/OFFSET pages tile the list without overlap or gaps."""
        ids = [self._create("Chat %d" % i)["id"] for i in range(5)]
        for chat_id in ids:
            self.store.set_status(chat_id, "do_later")
        # Pin descending updated order so the full order is deterministic.
        for index, chat_id in enumerate(ids):
            self._set_updated(chat_id, float(100 - index))
        expected = ids  # most recently updated first == creation order
        page1 = self.store.list_chats_by_status("do_later", 2, 0)
        page2 = self.store.list_chats_by_status("do_later", 2, 2)
        page3 = self.store.list_chats_by_status("do_later", 2, 4)
        self.assertEqual([r["id"] for r in page1], expected[:2])
        self.assertEqual([r["id"] for r in page2], expected[2:4])
        self.assertEqual([r["id"] for r in page3], expected[4:])

    def test_status_list_title_filter_matches_case_insensitively(self):
        """The filter matches case-insensitive substrings before paging."""
        keep = self._create("Weekly Report")
        also = self._create("my REPORTS")
        self._create("Unrelated")
        for chat in (keep, also):
            self.store.set_status(chat["id"], "archived")
        rows = self.store.list_chats_by_status("archived", 10,
                                               title_filter="report")
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([keep["id"], also["id"]]))
        rows = self.store.list_chats_by_status("archived", 10,
                                               title_filter="REPORT")
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([keep["id"], also["id"]]))

    def test_status_list_title_filter_escapes_like_wildcards(self):
        """``%`` and ``_`` in the filter match literally, not as wildcards."""
        literal = self._create("100% done")
        underscore = self._create("snake_case")
        wildcard_bait = self._create("100Xdone")
        for chat in (literal, underscore, wildcard_bait):
            self.store.set_status(chat["id"], "do_later")
        rows = self.store.list_chats_by_status("do_later", 10,
                                               title_filter="100%")
        self.assertEqual([r["id"] for r in rows], [literal["id"]])
        rows = self.store.list_chats_by_status("do_later", 10,
                                               title_filter="snake_case")
        self.assertEqual([r["id"] for r in rows], [underscore["id"]])

    def test_status_list_filter_runs_before_paging(self):
        """The filter runs before LIMIT/OFFSET (page 2 of filtered set)."""
        first = self._create("Alpha task")
        second = self._create("Beta task")
        third = self._create("Gamma task")
        for chat in (first, second, third):
            self.store.set_status(chat["id"], "do_later")
        # updated order: gamma (newest) > beta > alpha.
        self._set_updated(third["id"], 300.0)
        self._set_updated(second["id"], 200.0)
        self._set_updated(first["id"], 100.0)
        page = self.store.list_chats_by_status("do_later", 1, 1,
                                               title_filter="task")
        self.assertEqual([r["id"] for r in page], [second["id"]])

    def test_status_list_validates_arguments(self):
        """Unknown status, negative, or non-int paging raise ValueError."""
        chat = self._create("A")
        self.store.set_status(chat["id"], "archived")
        for bad_call in (
            lambda: self.store.list_chats_by_status("nope", 10),
            lambda: self.store.list_chats_by_status("Live", 10),
            lambda: self.store.list_chats_by_status("archived", -1),
            lambda: self.store.list_chats_by_status("archived", 0, -1),
            lambda: self.store.list_chats_by_status("archived", 2.5),
            lambda: self.store.list_chats_by_status("archived", "5"),
            lambda: self.store.list_chats_by_status("archived", True),
        ):
            with self.assertRaises(ValueError):
                bad_call()

    # -- archived wrapper -------------------------------------------------------

    def test_archive_and_unarchive_round_trip_via_the_wrapper(self):
        """The archive wrappers move the chat between live and archived."""
        chat = self._create("A")
        updated = self.store.archive_chat(chat["id"])
        self.assertEqual(updated["status"], "archived")
        self.assertEqual([c["id"] for c in self.store.list_chats()], [])
        self.assertEqual([r["id"] for r in self.store.list_archived_chats(10)],
                         [chat["id"]])
        updated = self.store.unarchive_chat(chat["id"])
        self.assertEqual(updated["status"], "live")
        self.assertEqual([c["id"] for c in self.store.list_chats()],
                         [chat["id"]])

    def test_list_archived_wrapper_paging_and_filter(self):
        """The wrapper forwards paging and the title filter."""
        keep = self._create("Keep me")
        also = self._create("Also keep")
        self._create("Drop")
        for chat in (keep, also):
            self.store.set_status(chat["id"], "archived")
            self._set_updated(chat["id"], 100.0)
        rows = self.store.list_archived_chats(10, title_filter="keep")
        self.assertEqual(sorted([r["id"] for r in rows]),
                         sorted([keep["id"], also["id"]]))
        # Paging forwards: with equal timestamps the tie order (id desc)
        # is deterministic, so page size 1 tiles the filtered set.
        expected = sorted([keep["id"], also["id"]], reverse=True)
        page1 = self.store.list_archived_chats(1, 0, title_filter="keep")
        page2 = self.store.list_archived_chats(1, 1, title_filter="keep")
        self.assertEqual([r["id"] for r in page1], expected[:1])
        self.assertEqual([r["id"] for r in page2], expected[1:])


class ChatStatusRawColumnTest(unittest.TestCase):
    """Direct-column checks that bypass the store's API layer."""

    def setUp(self):
        import tempfile
        self.tmpdir = tempfile.mkdtemp(prefix="test-chat-status-")
        self.catalogue = os.path.join(self.tmpdir, "chats.db")
        self.store = ChatStore(self.catalogue, journal_mode="OFF")

    def tearDown(self):
        self.store.close()
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_default_column_value_is_live(self):
        """Every freshly created chat row has status = 'live' in the DB."""
        chat = self.store.create_chat("A")
        conn = inspect_connect(self.catalogue)
        try:
            row = conn.execute(
                "SELECT status FROM chats WHERE id = ?",
                (chat["id"],)).fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], "live")

    def test_archived_column_is_gone(self):
        """The superseded boolean ``archived`` column no longer exists."""
        chat = self.store.create_chat("A")
        self.store.set_status(chat["id"], "archived")
        conn = inspect_connect(self.catalogue)
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(chats)")]
        finally:
            conn.close()
        self.assertNotIn("archived", cols)
        self.assertIn("status", cols)


class ChatStatusEnumTest(unittest.TestCase):
    """The enum itself."""

    def test_statuses_are_exactly_the_three_named_values(self):
        self.assertEqual(set(CHAT_STATUSES), {"live", "do_later", "archived"})
        self.assertEqual(CHAT_STATUSES[0], "live")


if __name__ == "__main__":
    unittest.main()
