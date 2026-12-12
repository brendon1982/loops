#!/usr/bin/env python3
"""Shared DB-template test harness for the board-tool test modules.

The board-tool suites (``tools/test_goal_*.py``,
``tools/test_board_*.py``, ``tools/test_feature_tools.py``) each build a
full ``BoardStore`` per
test — migrations, FTS bootstrap, and seed — inside a fresh
``TemporaryDirectory``. This module extracts the pre-migrated-template
pattern (goal 05): one template database per test class, one copy per
test, opened through ``tools.board_support.get_board_store``.

Import discipline: this module must not hard-depend on ``ralphman`` at
import time (the board tools import ``ralphman.board`` defensively).
The ``ralphman`` import happens lazily inside ``setUpClass`` only, via
the same defensive ``get_board_store`` entry point the tests use.

Usage::

    from tools.db_template import BoardToolTemplateMixin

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

from tools.board_support import get_board_store  # noqa: E402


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
        from tools.test_tools_helpers import detect_test_shell
        cls.shell, cls.kind = detect_test_shell()


__all__ = ["BoardToolTemplateMixin", "ShellDetectionMixin"]


if __name__ == "__main__":
    unittest.main()