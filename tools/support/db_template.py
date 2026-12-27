#!/usr/bin/env python3
"""Shared DB-template test harness for the board-tool test modules.

The board-tool suites (``tools/feature_board/test_goal_*.py``,
``tools/feature_board/test_board_*.py``, ``tools/feature_board/test_feature_tools.py``) each build a
full ``BoardStore`` per
test — migrations, FTS bootstrap, and seed — inside a fresh
``TemporaryDirectory``. This module extracts the pre-migrated-template
pattern: one template database per test class, one copy per
test, opened through ``tools.feature_board.board_support.get_board_store``.

Import discipline: this module must not hard-depend on ``ralphman`` at
import time (the board tools import ``ralphman.board`` defensively).
The ``ralphman`` import happens lazily inside ``setUpClass`` only, via
the same defensive ``get_board_store`` entry point the tests use.

Usage::

    from tools.support.db_template import BoardToolTemplateMixin

    class MyToolTests(BoardToolTemplateMixin, unittest.TestCase):
        def setUp(self):
            super().setUp()   # self.workspace / self.board_path / self.store
            ...

``setUp`` provides ``self.workspace`` (a fresh subdirectory of the
class temp dir), ``self.board_path`` (``<workspace>/data/board.db``,
the template copy), and ``self.store`` (opened with the test-only
``journal_mode="OFF"`` seam). ``tearDown`` removes the test's
subdirectory; ``tearDownClass`` removes the whole class temp dir.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.feature_board.board_support import get_board_store  # noqa: E402


class BoardToolTemplateMixin:
    """One pre-migrated board template per class, one copy per test.

    Class attributes (set by ``setUpClass``/``tearDownClass``):

    ``_template_tmpdir``
        The class temp directory (removed on class teardown).
    ``_template_path``
        The pre-migrated template database inside it.
    """

    #: Test-only journal-mode seam for the template and the per-test
    #: store (see ``tools/sqlite_conn.py``). Production code never sees
    #: it; ``get_board_store``'s default (``None`` -> WAL) is unchanged.
    template_journal_mode = "OFF"

    @classmethod
    def setUpClass(cls):
        # One temp dir per class instead of per test: the expensive part
        # is mkdtemp/rmtree on Windows, not the per-test database inside
        # it. Each test still gets a fresh, isolated store.
        super().setUpClass()
        cls._template_tmpdir = tempfile.mkdtemp(prefix="tools-db-template-")
        # Pre-migrated template database: one full migration run per
        # class instead of per test. The ralphman import happens here,
        # lazily — never at module import time (import discipline).
        cls._template_path = os.path.join(cls._template_tmpdir, "template.db")
        store = get_board_store(cls._template_path,
                                journal_mode=cls.template_journal_mode)
        if isinstance(store, str):
            # Degrade loudly: a template that failed to build means
            # every test in the class would fail confusingly.
            raise RuntimeError(f"board template build failed: {store}")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._template_tmpdir, ignore_errors=True)

    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="test-",
                                     dir=self._template_tmpdir)
        self.workspace = Path(self.temp)
        self.board_path = os.path.join(str(self.workspace), "data", "board.db")
        os.makedirs(os.path.dirname(self.board_path), exist_ok=True)
        shutil.copyfile(self._template_path, self.board_path)
        self.store = get_board_store(self.board_path, self.workspace,
                                     journal_mode=self.template_journal_mode)

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)


class ShellDetectionMixin:
    """Detects the test shell once per class (was once per test).

    ``detect_test_shell()`` is pure and cheap, but the board-tool base
    classes call it per test; folding it into the class-level setup
    keeps the per-test path minimal.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from tools.support.tools_helpers import detect_test_shell
        cls.shell, cls.kind = detect_test_shell()


class PathsTemplateMixin:
    """``paths.configure()`` per test, board store built from a template.

    For the ``paths``-shaped tool test modules (e.g. ``test_chat_rename.py``,
    ``test_compact.py``): each test still runs the full
    ``paths.configure()`` into its own temp dir (settings store, chat
    store, path constants — all unchanged). ``configure()`` no longer
    builds a board store at all (the real module constructs it lazily),
    so the mixin seeds the configured path with a copy of a class-level
    pre-migrated template and assigns a store opened over it. The fresh
    empty file is never migrated: the replacement store's migration
    check is a cheap no-op (the copy is already current).

    The mixin does NOT touch ``self.tmpdir`` or ``self._orig`` — the
    consumer's ``setUp``/``tearDown`` keep owning those (the snapshot
    of ``paths`` attributes and the temp-dir removal stay exactly as
    they were). It only adds the class-level template and the store
    replacement around the ``paths.configure()`` call.

    Import discipline: like :class:`BoardToolTemplateMixin`, no
    ``ralphman`` import happens at module load time. The board store
    class is resolved lazily through ``tools.feature_board.board_support.get_board_store``
    inside ``setUpClass``/``configure_paths`` only.

    Usage::

        class MyToolTest(PathsTemplateMixin, unittest.TestCase):
            def setUp(self):
                super().setUp()   # class template dir + per-test copy
                self.tmpdir = ...
                self._orig = ...
                self.configure_paths(paths)   # instead of paths.configure(...)

    ``configure_paths()`` runs ``paths.configure()`` with the module's
    ``template_journal_mode`` seam and then swaps in the template-backed
    board store.
    """

    #: Test-only journal-mode seam for the template and the replacement
    #: store. ``"OFF"`` skips the WAL close-time checkpoint; modules
    #: that must keep the production default override this to ``None``.
    template_journal_mode = "OFF"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._template_tmpdir = tempfile.mkdtemp(prefix="tools-db-template-")
        # Pre-migrated template database: one full migration run per
        # class instead of per test. The ralphman import happens here,
        # lazily — never at module import time (import discipline).
        cls._template_path = os.path.join(cls._template_tmpdir, "template.db")
        store = get_board_store(cls._template_path,
                                journal_mode=cls.template_journal_mode)
        if isinstance(store, str):
            # Degrade loudly: a template that failed to build means
            # every test in the class would fail confusingly.
            raise RuntimeError(f"board template build failed: {store}")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._template_tmpdir, ignore_errors=True)

    def setUp(self):
        # Per-test copy of the template; the consumer's setUp creates
        # its own temp dir and calls ``configure_paths()``.
        self._board_copy_dir = tempfile.mkdtemp(prefix="test-",
                                                dir=self._template_tmpdir)
        self._board_copy_path = os.path.join(self._board_copy_dir,
                                             "board.db")
        shutil.copyfile(self._template_path, self._board_copy_path)

    def tearDown(self):
        shutil.rmtree(self._board_copy_dir, ignore_errors=True)

    def configure_paths(self, paths_module, root, data_dir=None,
                        board_file=None, instance=None):
        """``paths.configure()`` + template-backed board store swap.

        Runs ``paths_module.configure()`` with ``template_journal_mode``
        (the same seam the module passed before; ``configure()`` builds
        no board store at all, so the per-test migration run never
        happens). The per-test template copy is then moved onto the
        configured board path (``paths_module.BOARD_DB_FILE``) and the store is
        opened over it: the file carries the template's schema, so the
        store's migration check is a cheap no-op.

        ``board_file`` overrides the destination: modules that use the
        board database as their durable event log may pass their own
        file name inside ``root`` so the log and any lazily-built
        ``paths`` board store stay on separate files — both
        pre-migrated from the same template. With an override,
        ``paths.board_store`` is left untouched; the opened store is
        returned instead.
        """
        paths_module.configure(root=root,
                               data_dir=data_dir,
                               instance=instance,
                               journal_mode=self.template_journal_mode)
        board_path = board_file or paths_module.BOARD_DB_FILE
        # Seed the destination with the pre-migrated template before
        # opening the store, so the migration run is a no-op (and the
        # empty file is never migrated at all).
        # ``configure()`` has already created the data directory (or
        # ``root``, which the caller's file lives inside).
        shutil.move(self._board_copy_path, board_path)
        store = get_board_store(board_path,
                                journal_mode=self.template_journal_mode)
        if isinstance(store, str):
            raise RuntimeError(f"board template store failed: {store}")
        if board_file is None:
            paths_module.board_store = store
        return store


__all__ = ["BoardToolTemplateMixin", "PathsTemplateMixin",
           "ShellDetectionMixin"]


if __name__ == "__main__":
    unittest.main()
