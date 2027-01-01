#!/usr/bin/env python3
"""Shared harness for the ``test_board_migrations_*`` test modules.

Split out of the former ``test_board_migrations.py`` (goal: split by
area — schema registration, board step-up paths, goal schema).

Provides the sqlite inspection helpers used by the step-up tests and
the shared temp-dir database lifecycle (``BoardMigrationsTestCase``).
"""

import os
import shutil
import sys
import tempfile
import unittest

# Import both modules through the ralphman package. Importing them bare
# (via a sys.path entry pointing at ralphman/) would load a *second copy*
# of each module under a different name; the copy would re-register its
# Schema objects in the shared registry, breaking identity comparisons
# depending on which test module ran first in the process.
# Make the workspace root importable so ``from ralphman import ...``
# works no matter where the test runner is started from. The runner may
# start inside ralphman/ (``discover -s tests -t tests``), where the
# package root is two levels up; ``..`` from this file is ralphman/.
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
for _root in (os.path.join(_TESTS_DIR, "..", ".."),
              os.path.join(_TESTS_DIR, "..")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from ralphman import migrations  # noqa: E402,F401
from ralphman.migrations import board_migrations  # noqa: E402,F401

get_schema = migrations.get_schema


def _user_version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _tables(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'"))


def _columns(conn, table):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def _indexes(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND name NOT LIKE 'sqlite_%'"))


class BoardMigrationsTestCase(unittest.TestCase):
    """Shared temp-dir database lifecycle for the migration tests."""

    tmp_prefix = "ralphman-board-mig-test-"
    db_name = "board.db"

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix=self.tmp_prefix)
        self.db_path = os.path.join(self.tmpdir, self.db_name)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _connect(self):
        return migrations.connect(self.db_path)
