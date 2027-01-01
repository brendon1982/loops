#!/usr/bin/env python3
"""Shared DB-template test harness.

Several test modules build a fresh, fully migrated database per test
(``BoardStore``, ``ChatStore``, ``ProgressStore`` ...). The expensive
part is the migration run (plus, for the board store, the FTS
bootstrap) — not the file copy. This module
extracts the pre-migrated-template pattern that first appeared in
``test_board.py`` into one reusable mixin:

* **class level** — one template database is built per test class
  (``setUpClass``); the class temp dir holds the template plus one
  subdirectory per test;
* **per test** — ``setUp`` creates an isolated subdirectory, copies the
  template into it, and (optionally) opens a store over the copy;
* **cleanup** — ``tearDown`` removes the test's subdirectory,
  ``tearDownClass`` removes the whole class temp dir.

The template is built through the test-only ``journal_mode`` seam
(``tools/support/sqlite_conn.py``): ``"OFF"`` skips the WAL close-time
checkpoint for throwaway databases, ``None`` keeps the production
default (WAL) — modules whose tests exercise concurrent access (e.g.
``test_coordinator.py``) must keep ``None``. The seam never reaches
production code: it is a keyword argument the production call sites
never pass.

Isolation rules: the template is read-only after class setup (tests
only ever copy it), every test writes into its own subdirectory, and
nothing is cached at module level — the mixin is safe under the
parallel runner (which shards by module across processes) and does not
depend on test execution order.

Usage (board store, the common case)::

    from db_template import BoardTemplateMixin

    class MyTest(BoardTemplateMixin, unittest.TestCase):
        def setUp(self):
            super().setUp()          # copies template -> self.board_path
            self.store = BoardStore(self.board_path, journal_mode="OFF")

``self.tmpdir`` is the per-test directory, ``self.board_path`` the
copied database path. Subclasses may override ``open_store`` to open a
different store (or return ``None`` to skip opening one).

The ``paths``-based API modules use :func:`configure_paths_with_template`
instead: ``paths.configure()`` no longer builds a board store at all
(the store is lazy — see ``paths.get_board_store``), so the helper
seeds the configured path with a template copy and assigns a store
opened over it to ``paths.board_store`` — see
:class:`PathsTemplateMixin` for the details.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

# Import the migrations package the same way board.py/chats.py do, so
# both refer to the same module object (and the same schema registry).
# Importing the package also imports board_migrations/chat_migrations,
# registering their schemas.
# ``db_template`` may be imported from anywhere (e.g. the loop tests),
# so make sure the directories holding these modules are on sys.path.
import os as _os
import sys as _sys

_HERE = _os.path.dirname(_os.path.abspath(__file__))
for _p in (_HERE,
           _os.path.dirname(_HERE),
           _os.path.join(_os.path.dirname(_HERE), "migrations")):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations  # noqa: F401

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.board import BoardStore  # noqa: E402
from ralphman.chats import ChatStore  # noqa: E402
try:
    from ralphman.loop.progress_store import ProgressStore  # noqa: E402
except ImportError:  # running with ralphman/ itself on sys.path
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_HERE)))
    from ralphman.loop.progress_store import ProgressStore  # noqa: E402


class BoardTemplateMixin:
    """One pre-migrated board template per class, one copy per test.

    ``setUp`` creates ``self.tmpdir`` (a fresh subdirectory of the
    class temp dir) and copies the template to ``self.board_path``;
    ``open_store`` then opens a ``BoardStore`` over the copy with the
    test-only ``journal_mode`` seam and assigns it to ``self.store``.

    Class attributes (set by ``setUpClass``/``tearDownClass``):

    ``_template_tmpdir``
        The class temp directory (removed on class teardown).
    ``_template_path``
        The pre-migrated template database inside it.
    """

    #: Test-only journal-mode seam for the template and the per-test
    #: store. ``"OFF"`` skips the WAL close-time checkpoint; modules
    #: that exercise concurrent access must override this to ``None``
    #: (the production default) — see ``test_coordinator.py``.
    template_journal_mode = "OFF"

    #: Filename of the copied database inside the per-test directory.
    template_filename = "board.db"

    @classmethod
    def setUpClass(cls):
        # One temp dir per class instead of per test: the expensive part
        # is mkdtemp/rmtree on Windows, not the per-test database inside
        # it. Each test still gets a fresh, isolated store.
        cls._template_tmpdir = tempfile.mkdtemp(prefix="ralphman-db-template-")
        # Pre-migrated template database: one full migration run per
        # class instead of per test. Each test copies the template into
        # its own subdirectory, so opening a store over the copy is
        # cheap (migrate is a no-op on an already-current database; the
        # FTS bootstrap and loop-config seed are idempotent checks).
        cls._template_path = os.path.join(cls._template_tmpdir, "template.db")
        BoardStore(cls._template_path,
                   journal_mode=cls.template_journal_mode)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._template_tmpdir, ignore_errors=True)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="test-",
                                       dir=self._template_tmpdir)
        self.board_path = os.path.join(self.tmpdir, self.template_filename)
        shutil.copyfile(self._template_path, self.board_path)
        self.store = self.open_store()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def open_store(self) -> BoardStore:
        """Open the per-test store over the template copy.

        Override to open a different store, or return ``None`` to skip
        opening one (the copy is still made — e.g.
        ``LoopConfigSeedTest`` inspects the raw database).
        """
        return BoardStore(self.board_path,
                          journal_mode=self.template_journal_mode)


class ChatTemplateMixin:
    """One pre-migrated chat catalogue per class, one copy per test.

    Same pattern as :class:`BoardTemplateMixin` for ``ChatStore``: the
    catalogue migration runs once per class, each test copies the
    catalogue into its own subdirectory (per-chat databases are created
    lazily inside it, so isolation is unchanged). ``self.catalogue`` is
    the copied catalogue path; ``self.store`` the opened store.
    """

    #: Test-only journal-mode seam (see :attr:`BoardTemplateMixin`).
    template_journal_mode = "OFF"

    #: Filename of the copied catalogue inside the per-test directory.
    template_filename = "chats.db"

    @classmethod
    def setUpClass(cls):
        cls._template_tmpdir = tempfile.mkdtemp(prefix="ralphman-db-template-")
        cls._template_path = os.path.join(cls._template_tmpdir, "template.db")
        cls._template_store = ChatStore(cls._template_path,
                                        journal_mode=cls.template_journal_mode)

    @classmethod
    def tearDownClass(cls):
        # Close the template store: it carries a chat-store-flush timer
        # thread that must not outlive the class (the chat-store-flush
        # guard fails the module otherwise).
        cls._template_store.close()
        shutil.rmtree(cls._template_tmpdir, ignore_errors=True)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="test-",
                                       dir=self._template_tmpdir)
        self.catalogue = os.path.join(self.tmpdir, self.template_filename)
        shutil.copyfile(self._template_path, self.catalogue)
        self.store = self.open_store()

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def open_store(self) -> ChatStore:
        """Open the per-test store over the template copy."""
        return ChatStore(self.catalogue,
                         journal_mode=self.template_journal_mode)


class GoalTemplateMixin:
    """One pre-migrated goal database per class, one copy per test.

    Same pattern as :class:`BoardTemplateMixin` for the loop's goal
    database (``ProgressStore``): the goal-schema migration runs once
    per class, each test copies the template into its own subdirectory
    and opens a fresh ``ProgressStore`` over the copy. ``self.db_path``
    is the copied database path; subclasses open the store themselves
    (there is no long-lived store to close — ``ProgressStore`` connects
    per read/write).
    """

    #: Test-only journal-mode seam (see :attr:`BoardTemplateMixin`).
    template_journal_mode = "OFF"

    #: Filename of the copied database inside the per-test directory.
    template_filename = "goal.db"

    @classmethod
    def setUpClass(cls):
        cls._template_tmpdir = tempfile.mkdtemp(prefix="ralphman-db-template-")
        cls._template_path = os.path.join(cls._template_tmpdir, "template.db")
        ProgressStore(cls._template_path,
                      journal_mode=cls.template_journal_mode)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._template_tmpdir, ignore_errors=True)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="test-",
                                       dir=self._template_tmpdir)
        self.db_path = os.path.join(self.tmpdir, self.template_filename)
        shutil.copyfile(self._template_path, self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)


def configure_paths_with_template(paths_module, tmpdir, data_dir=None,
                                  journal_mode="OFF", template_path=None):
    """``paths.configure()`` with the board store built from a template.

    Runs ``paths.configure()`` (which only recomputes paths and leaves
    the board store unset — the real module builds it lazily) and then
    copies the template over ``paths_module.BOARD_DB_FILE`` (the
    configured path) and assigns a store opened over the copy to
    ``paths_module.board_store`` — the documented "tests may replace
    ``paths.board_store`` directly" contract that ``paths.get_board_store()``
    honours. Because the file now carries the template's schema, the
    store's migration check is a cheap no-op: the per-test migration
    run never happens (nothing ever migrates the empty file).
    ``template_path`` acts as the flag deciding between the two modes;
    with ``None`` nothing is copied or replaced — but the board store
    still stays unset until something builds it lazily.

    The caller owns cleanup: remove ``tmpdir`` in the test's
    ``tearDown`` (the replacement store lives inside it).
    """
    if template_path is None:
        paths_module.configure(root=tmpdir,
                               data_dir=data_dir,
                               journal_mode=journal_mode)
        return
    paths_module.configure(root=tmpdir,
                           data_dir=data_dir,
                           journal_mode=journal_mode)
    board_path = paths_module.BOARD_DB_FILE
    # Seed the configured file with the pre-migrated template before
    # opening the store, so the migration run is a no-op (and the empty
    # file is never migrated at all). ``configure()`` has already
    # created the data directory.
    shutil.copyfile(template_path, board_path)
    store = BoardStore(board_path, journal_mode=journal_mode)
    paths_module.board_store = store


class PathsTemplateMixin:
    """``paths.configure()`` per test, board store built from a template.

    For the ``paths``-based API modules (``test_board_api.py``,
    ``test_features_api.py``, ``test_board_sse.py``): each test still
    runs the full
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

    Usage::

        class MyApiTest(PathsTemplateMixin, unittest.TestCase):
            def setUp(self):
                super().setUp()   # class template dir + per-test copy
                self.tmpdir = ...
                self._orig = ...
                self.configure_paths()   # instead of paths.configure(...)

    ``configure_paths()`` runs ``paths.configure()`` with the module's
    ``template_journal_mode`` seam and then swaps in the template-backed
    board store. ``template_journal_mode = None`` keeps the production
    WAL default (e.g. ``test_board_sse.py``, which configures without
    the seam today).
    """

    #: Test-only journal-mode seam for the template and the replacement
    #: store. ``"OFF"`` skips the WAL close-time checkpoint; modules
    #: that must keep the production default override this to ``None``.
    template_journal_mode = "OFF"

    @classmethod
    def setUpClass(cls):
        cls._template_tmpdir = tempfile.mkdtemp(prefix="ralphman-db-template-")
        cls._template_path = os.path.join(cls._template_tmpdir, "template.db")
        BoardStore(cls._template_path,
                   journal_mode=cls.template_journal_mode)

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

        ``instance`` is forwarded to ``configure()`` for the tests that
        exercise the multi-instance parameterization; note the per-test
        template copy supports a single ``configure()`` call per test.

        Runs ``paths_module.configure()`` with ``template_journal_mode``
        (the same seam the module passed before; ``configure()`` builds
        no board store at all, so the per-test migration run never
        happens). The per-test template copy is then moved onto the
        configured board path (``paths_module.BOARD_DB_FILE``) and the store is
        opened over it: the file carries the template's schema, so the
        store's migration check is a cheap no-op. Moving (not just
        opening elsewhere) keeps ``paths.BOARD_DB_FILE`` — which
        ``events_log`` and other lazily-resolved consumers read
        directly — pointing at the same migrated file.

        ``board_file`` overrides the destination: modules that use the
        board database as their durable event log (``EventLog`` opens
        the file directly, never through ``paths``) may pass their own
        file name inside ``root`` so the log and any lazily-built
        ``paths`` board store stay on separate files — both pre-migrated
        from the same template. With an override, ``paths.board_store``
        is left untouched; the opened store is returned instead.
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
        store = BoardStore(board_path,
                           journal_mode=self.template_journal_mode)
        if board_file is None:
            paths_module.board_store = store
        return store
