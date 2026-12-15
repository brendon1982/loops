#!/usr/bin/env python3
"""Unit tests for the shared DB-template test harness.

Covers the harness contract itself: the template is built once per
class, each test gets an isolated copy, cleanup removes everything,
and the ``journal_mode`` seam never reaches production defaults.

Run with:  python -m unittest ralphman.tests.test_db_template -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from db_template import (  # noqa: E402
    BoardTemplateMixin,
    ChatTemplateMixin,
    PathsTemplateMixin,
    configure_paths_with_template,
)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.test_db import (  # noqa: E402
    inspect_connect,
    journal_mode_of as _journal_mode,
)

# Canonical snapshot list of every mutable ``paths`` attribute.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths_snapshot import (  # noqa: E402
    snapshot_paths,
    restore_paths,
)


def _user_version(path):
    """The database file's ``PRAGMA user_version`` (0 when absent)."""
    if not os.path.exists(path):
        return None
    conn = inspect_connect(path)
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class _BoardTemplateConsumer(BoardTemplateMixin, unittest.TestCase):
    """Plain consumer: the mixin's default setUp/tearDown behaviour."""

    def test_noop(self):
        pass


class _BoardTemplateNoStore(BoardTemplateMixin, unittest.TestCase):
    """Consumer that skips opening a store (raw-database inspection)."""

    def open_store(self):
        return None

    def test_noop(self):
        pass


class _BoardTemplateWal(BoardTemplateMixin, unittest.TestCase):
    """Consumer that keeps the production WAL default (concurrency)."""

    template_journal_mode = None

    def test_noop(self):
        pass


class _ChatTemplateConsumer(ChatTemplateMixin, unittest.TestCase):
    """Plain consumer of the chat template mixin."""

    def test_noop(self):
        pass


class BoardTemplateMixinTest(unittest.TestCase):
    """Drives the mixin through consumer instances.

    The mixin's setUp/tearDown run on the *consumer* class, so each
    test constructs a consumer instance explicitly (with a real test
    method name) and calls setUp/tearDown itself.
    """

    @classmethod
    def setUpClass(cls):
        _BoardTemplateConsumer.setUpClass()

    @classmethod
    def tearDownClass(cls):
        _BoardTemplateConsumer.tearDownClass()

    def _consumer(self):
        return _BoardTemplateConsumer("test_noop")

    def test_template_is_built_once_per_class(self):
        # setUpClass builds exactly one template file in the class dir.
        self.assertTrue(os.path.isfile(_BoardTemplateConsumer._template_path))
        entries = [name for name in os.listdir(_BoardTemplateConsumer._template_tmpdir)
                   if name.endswith(".db")]
        self.assertEqual(entries, ["template.db"])

    def test_each_test_gets_an_isolated_copy(self):
        # A fresh instance simulates the next test in the class: the
        # store must start empty even though this test wrote.
        first = self._consumer()
        first.setUp()
        try:
            first.store.create_card("This test's card", feature_id=_fid(first.store))
            other = self._consumer()
            other.setUp()
            try:
                self.assertEqual(other.store.list_cards(), [])
                self.assertNotEqual(other.tmpdir, first.tmpdir)
            finally:
                other.tearDown()
        finally:
            first.tearDown()

    def test_copy_is_a_real_file_in_the_test_dir(self):
        consumer = self._consumer()
        consumer.setUp()
        try:
            self.assertTrue(os.path.isfile(consumer.board_path))
            self.assertEqual(os.path.dirname(consumer.board_path), consumer.tmpdir)
            self.assertTrue(consumer.tmpdir.startswith(_BoardTemplateConsumer._template_tmpdir))
        finally:
            consumer.tearDown()

    def test_template_is_never_modified_by_a_test(self):
        consumer = self._consumer()
        consumer.setUp()
        try:
            consumer.store.create_card("Write on the copy only", feature_id=_fid(consumer.store))
            # The template file itself must be untouched (no cards
            # written through the copy).
            from board import BoardStore
            template_store = BoardStore(_BoardTemplateConsumer._template_path,
                                        journal_mode="OFF")
            self.assertEqual(template_store.list_cards(), [])
        finally:
            consumer.tearDown()

    def test_no_store_variant_still_copies_the_template(self):
        other = _BoardTemplateNoStore("test_noop")
        other.setUpClass()
        other.setUp()
        try:
            self.assertIsNone(other.store)
            self.assertTrue(os.path.isfile(other.board_path))
        finally:
            other.tearDown()
            other.tearDownClass()

    def test_teardown_removes_the_test_directory(self):
        consumer = self._consumer()
        consumer.setUp()
        tmpdir = consumer.tmpdir
        consumer.tearDown()
        self.assertFalse(os.path.exists(tmpdir))

    def test_zz_class_teardown_removes_everything(self):
        # Named last (alphabetical order): the class dir is gone after
        # this, so no other test may use the consumer class afterwards.
        cls = _BoardTemplateConsumer
        tmpdir = cls._template_tmpdir
        template = cls._template_path
        cls.tearDownClass()
        self.assertFalse(os.path.exists(tmpdir))
        self.assertFalse(os.path.exists(template))

    def test_seam_off_skips_wal_for_test_databases(self):
        # The default seam ("OFF") means the throwaway databases never
        # carry WAL files - the whole point of the seam. journal_mode
        # is a durable property of the file: once the last connection
        # closes, a non-WAL database reverts to "delete" (same check as
        # JournalModeSeamTest in test_board.py).
        consumer = self._consumer()
        consumer.setUp()
        try:
            self.assertNotEqual(_journal_mode(consumer.board_path).lower(), "wal")
            self.assertFalse(os.path.exists(consumer.board_path + "-wal"))
            self.assertFalse(os.path.exists(consumer.board_path + "-shm"))
        finally:
            consumer.tearDown()

    def test_seam_none_keeps_the_production_wal_default(self):
        # A module that overrides the seam to None (concurrency tests)
        # must get exactly the production behaviour: WAL.
        other = _BoardTemplateWal("test_noop")
        other.setUpClass()
        other.setUp()
        try:
            self.assertEqual(_journal_mode(other.board_path), "wal")
        finally:
            other.tearDown()
            other.tearDownClass()


class ChatTemplateMixinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ChatTemplateConsumer.setUpClass()

    @classmethod
    def tearDownClass(cls):
        _ChatTemplateConsumer.tearDownClass()

    def _consumer(self):
        return _ChatTemplateConsumer("test_noop")

    def test_template_is_built_once_per_class(self):
        self.assertTrue(os.path.isfile(_ChatTemplateConsumer._template_path))
        entries = [name for name in os.listdir(_ChatTemplateConsumer._template_tmpdir)
                   if name.endswith(".db")]
        self.assertEqual(entries, ["template.db"])

    def test_each_test_gets_an_isolated_catalogue(self):
        first = self._consumer()
        first.setUp()
        try:
            first.store.create_chat("This test's chat")
            self.assertTrue(first.store.list_chats())
            other = self._consumer()
            other.setUp()
            try:
                self.assertEqual(other.store.list_chats(), [])
                self.assertNotEqual(other.tmpdir, first.tmpdir)
            finally:
                other.tearDown()
        finally:
            first.tearDown()

    def test_seam_off_skips_wal_for_test_databases(self):
        consumer = self._consumer()
        consumer.setUp()
        try:
            self.assertNotEqual(_journal_mode(consumer.catalogue).lower(), "wal")
            self.assertFalse(os.path.exists(consumer.catalogue + "-wal"))
            self.assertFalse(os.path.exists(consumer.catalogue + "-shm"))
        finally:
            consumer.tearDown()

    def test_zz_teardown_closes_and_removes_everything(self):
        # Named last (alphabetical order): the class dir is gone after
        # this, so no other test may use the consumer class afterwards.
        consumer = self._consumer()
        consumer.setUp()
        tmpdir = consumer.tmpdir
        consumer.tearDown()
        self.assertFalse(os.path.exists(tmpdir))


class _FakePaths:
    """Minimal stand-in for the ``paths`` module's configure contract."""

    def __init__(self):
        self.board_store = None
        self.BOARD_DB_FILE = None

    def configure(self, root=None, data_dir=None, journal_mode=None,
                  skip_board_store=False):
        self.data_dir = data_dir
        self.journal_mode = journal_mode
        self.skip_board_store = skip_board_store
        self.BOARD_DB_FILE = os.path.join(data_dir, "board.db")
        os.makedirs(data_dir, exist_ok=True)
        from board import BoardStore
        # Mirrors the real ``paths.configure()`` contract: the seam
        # skips the eager (fully migrated) construction entirely.
        if skip_board_store:
            self.board_store = None
        else:
            self.board_store = BoardStore(self.BOARD_DB_FILE,
                                          journal_mode=journal_mode)


class ConfigurePathsWithTemplateTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-db-template-cpt-")
        self.template_dir = tempfile.mkdtemp(prefix="ralphman-db-template-tpl-")
        self.template_path = os.path.join(self.template_dir, "template.db")
        from board import BoardStore
        BoardStore(self.template_path, journal_mode="OFF")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        shutil.rmtree(self.template_dir, ignore_errors=True)

    def test_configure_runs_then_replaces_the_board_store(self):
        paths = _FakePaths()
        configure_paths_with_template(paths, self.tmpdir,
                                      data_dir=os.path.join(self.tmpdir, "data"),
                                      journal_mode="OFF",
                                      template_path=self.template_path)
        self.assertEqual(paths.journal_mode, "OFF")
        self.assertTrue(paths.skip_board_store)
        self.assertIsNotNone(paths.board_store)
        self.assertEqual(paths.board_store.board_path, paths.BOARD_DB_FILE)
        self.assertEqual(paths.board_store.journal_mode, "OFF")
        self.assertEqual(paths.board_store.list_cards(), [])

    def test_replacement_store_is_functionally_identical(self):
        paths = _FakePaths()
        configure_paths_with_template(paths, self.tmpdir,
                                      data_dir=os.path.join(self.tmpdir, "data"),
                                      journal_mode="OFF",
                                      template_path=self.template_path)
        card = paths.board_store.create_card("Via the API", feature_id=_fid(paths.board_store))
        self.assertEqual(paths.board_store.get_card(card["id"])["title"],
                         "Via the API")

    def test_no_template_keeps_plain_configure_behaviour(self):
        paths = _FakePaths()
        configure_paths_with_template(paths, self.tmpdir,
                                      data_dir=os.path.join(self.tmpdir, "data"),
                                      journal_mode="OFF",
                                      template_path=None)
        self.assertFalse(paths.skip_board_store)
        self.assertIsNotNone(paths.board_store)
        self.assertEqual(paths.board_store.list_cards(), [])

    def test_template_path_skips_the_eager_migration_run(self):
        # With a template path supplied, configure() runs with the
        # skip_board_store seam: no eager (fully migrated) store is
        # built over the fresh empty file. The configured path is then
        # seeded with a copy of the pre-migrated template before the
        # replacement store opens, so its migration check is a cheap
        # no-op and the per-test migration run never happens.
        data_dir = os.path.join(self.tmpdir, "data")
        paths = _FakePaths()
        configure_paths_with_template(paths, self.tmpdir,
                                      data_dir=data_dir,
                                      journal_mode="OFF",
                                      template_path=self.template_path)
        self.assertTrue(paths.skip_board_store)
        self.assertIsNotNone(paths.board_store)
        # The contract holds: BOARD_DB_FILE still points at the
        # configured path and the replacement store is built over it —
        # but the file carries the template's schema (a copy), not a
        # migration run stamped onto an empty database.
        board_file = paths.BOARD_DB_FILE
        self.assertEqual(paths.board_store.board_path, board_file)
        template_version = _user_version(self.template_path)
        self.assertGreater(template_version, 0)
        self.assertEqual(_user_version(board_file), template_version)
        # The replacement store works end to end anyway (the copy is
        # already current, so its migration check is a no-op).
        card = paths.board_store.create_card("After the seam",
                                             feature_id=_fid(paths.board_store))
        self.assertEqual(paths.board_store.get_card(card["id"])["title"],
                         "After the seam")

    def test_seam_never_reaches_production_defaults(self):
        # The helper's default journal_mode is the test-only seam; the
        # production default (None -> WAL) is only reachable by passing
        # it explicitly, which production call sites never do.
        import inspect
        signature = inspect.signature(configure_paths_with_template)
        self.assertEqual(signature.parameters["journal_mode"].default, "OFF")

    def test_real_paths_configure_defaults_keep_production_behaviour(self):
        # Production byte-identity: the real paths module's configure()
        # carries skip_board_store defaulting to False (the eager, fully
        # migrated store), and the DB-template mixin passes True through
        # so the per-test migration run never happens.
        import inspect
        import paths as real_paths
        signature = inspect.signature(real_paths.configure)
        self.assertIn("skip_board_store", signature.parameters)
        self.assertFalse(signature.parameters["skip_board_store"].default)
        source = inspect.getsource(PathsTemplateMixin.configure_paths)
        self.assertIn("skip_board_store=True", source)

    def test_real_paths_configure_skips_the_board_store(self):
        # End-to-end on the real module: with the seam set, configure()
        # recomputes BOARD_DB_FILE but builds no board store (production
        # defaults untouched otherwise).
        import inspect
        import paths as real_paths
        tmpdir = tempfile.mkdtemp(prefix="ralphman-db-template-realpaths-")
        saved = snapshot_paths()
        try:
            real_paths.configure(root=tmpdir,
                                 data_dir=os.path.join(tmpdir, "data"),
                                 journal_mode="OFF",
                                 skip_board_store=True)
            self.assertIsNone(real_paths.board_store)
            self.assertFalse(os.path.exists(real_paths.BOARD_DB_FILE))
            self.assertTrue(real_paths.BOARD_DB_FILE.startswith(tmpdir))
            self.assertEqual(_user_version(real_paths.BOARD_DB_FILE), None)
        finally:
            restore_paths(saved)
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()